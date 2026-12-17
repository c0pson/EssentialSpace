from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from abc import ABC, abstractmethod
from pathlib import Path
import logging

from transformers.dynamic_module_utils import get_class_from_dynamic_module
from huggingface_hub import constants as hf_constants, snapshot_download
from transformers import AutoConfig, AutoModel, AutoProcessor
from safetensors.torch import load_file as load_safetensors
from transformers.utils import logging as hf_logging
from PIL import Image
import torch


def _patch_transformers_for_jina() -> None:
    from transformers.models.clip import modeling_clip

    if hasattr(modeling_clip, "clip_loss"):
        return

    def clip_loss(similarity: torch.Tensor) -> torch.Tensor:
        labels = torch.arange(len(similarity), device=similarity.device)
        caption_loss = torch.nn.functional.cross_entropy(similarity, labels)
        image_loss = torch.nn.functional.cross_entropy(similarity.t(), labels)
        return (caption_loss + image_loss) / 2.0

    modeling_clip.clip_loss = clip_loss


_JINA_NOISE = (
    # jina's remote code reads config.torch_dtype / config.use_return_dict, not ours.
    "`torch_dtype` is deprecated! Use `dtype` instead!",
    "`use_return_dict` is deprecated! Use `return_dict` instead!",
    # False positive: transformers flags any pre-5.0 hub tokenizer as Mistral, but
    # this one is XLM-RoBERTa; "fixing" it with fix_mistral_regex would break it.
    "from 'jinaai/jina-embeddings-v3' with an incorrect regex pattern",
)


class _DropMessages(logging.Filter):
    def __init__(self, messages: tuple[str, ...]):
        super().__init__()
        self.messages = messages

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(m in message for m in self.messages)


def _silence_jina_warnings() -> None:
    # Logger filters don't apply to child loggers' records, handler filters do.
    for handler in hf_logging.get_logger("transformers").handlers:
        if not any(isinstance(f, _DropMessages) for f in handler.filters):
            handler.addFilter(_DropMessages(_JINA_NOISE))


@contextmanager
def _hub_offline() -> Generator[None]:
    previous = hf_constants.HF_HUB_OFFLINE
    hf_constants.HF_HUB_OFFLINE = True
    try:
        yield
    finally:
        hf_constants.HF_HUB_OFFLINE = previous


def _l2_normalize(emb: torch.Tensor) -> torch.Tensor:
    return emb / emb.norm(dim=-1, keepdim=True)


def _features(output) -> torch.Tensor:
    """get_*_features returns the projected embedding: a tensor before transformers 5, after it an
    output object holding it in pooler_output."""
    return output if isinstance(output, torch.Tensor) else output.pooler_output


class Backend(ABC):
    def __init__(self, model_name: str, device: str):
        self.model_name = model_name
        self.device = device

    @abstractmethod
    def load(self) -> None: ...

    @abstractmethod
    def embed_image(self, image: Image.Image) -> torch.Tensor: ...

    @abstractmethod
    def embed_text(self, text: str) -> torch.Tensor: ...


class ClipBackend(Backend):
    def load(self) -> None:
        self.model = AutoModel.from_pretrained(self.model_name).to(self.device).eval()
        self.processor = AutoProcessor.from_pretrained(self.model_name)

    @torch.no_grad()
    def embed_image(self, image: Image.Image) -> torch.Tensor:
        inputs = self.processor(images=image, return_tensors="pt").to(self.device)
        return _l2_normalize(_features(self.model.get_image_features(**inputs)))

    @torch.no_grad()
    def embed_text(self, text: str) -> torch.Tensor:
        inputs = self.processor(
            text=[text], return_tensors="pt", padding=True, truncation=True
        ).to(self.device)  # CLIP caps text at 77 tokens
        return _l2_normalize(_features(self.model.get_text_features(**inputs)))


class JinaBackend(Backend):
    def __init__(self, model_name: str, device: str, truncate_dim: int | None = None):
        super().__init__(model_name, device)
        self.truncate_dim = truncate_dim

    def load(self) -> None:
        _patch_transformers_for_jina()
        _silence_jina_warnings()
        try:
            with _hub_offline():  # cache only: no update checks
                model = self._build_model()
        except OSError:  # something isn't cached yet
            model = self._build_model()
        self.model = model.to(self.device).eval()

    def _build_model(self):
        config = AutoConfig.from_pretrained(
            self.model_name,
            trust_remote_code=True,
            use_text_flash_attn=False,  # not installed; jina would warn and disable them anyway
            use_vision_xformers=False,
        )
        model_cls = get_class_from_dynamic_module(config.auto_map["AutoModel"], self.model_name)
        model = model_cls(config)

        state: dict[str, torch.Tensor] = {}
        for file in sorted(Path(snapshot_download(self.model_name)).glob("*.safetensors")):
            state.update(load_safetensors(file))
        missing, unexpected = model.load_state_dict(state, strict=False)
        if missing or unexpected:
            raise RuntimeError(
                f"{self.model_name}: checkpoint does not match the model "
                f"(missing: {missing[:5]}, unexpected: {unexpected[:5]})"
            )
        model.get_tokenizer()  # loaded lazily by jina; load now, while offline
        model.get_preprocess()
        return model

    def _as_tensor(self, arr) -> torch.Tensor:
        return torch.as_tensor(arr, device=self.device).reshape(1, -1).float()

    @torch.no_grad()
    def embed_image(self, image: Image.Image) -> torch.Tensor:
        emb = self.model.encode_image([image], truncate_dim=self.truncate_dim)
        return _l2_normalize(self._as_tensor(emb))

    @torch.no_grad()
    def embed_text(self, text: str) -> torch.Tensor:
        emb = self.model.encode_text([text], truncate_dim=self.truncate_dim)
        return _l2_normalize(self._as_tensor(emb))


class HuggingFaceProvider:
    def __init__(self, model: str, backend: type[Backend], device: str | None = None,
                 num_threads: int | None = None):
        self._model_name = model
        self._backend_cls = backend
        self._device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self._backend: Backend | None = None
        if self._device == "cpu" and num_threads:
            torch.set_num_threads(num_threads)  # leave the other cores to the desktop

    def _ensure_loaded(self) -> Backend:
        if self._backend is None:
            self._backend = self._backend_cls(self._model_name, self._device)
            self._backend.load()
        return self._backend

    def correlate(self, image: str | Path | Image.Image, note: str) -> float:
        backend = self._ensure_loaded()
        if not isinstance(image, Image.Image):
            image = Image.open(image).convert("RGB")
        image_emb = backend.embed_image(image)
        text_emb = backend.embed_text(note)
        return (image_emb @ text_emb.T).item()

    def correlate_percent(self, image: str | Path | Image.Image, note: str) -> float:
        return round((self.correlate(image, note) + 1.0) / 2.0 * 100.0, 1)
