from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from transformers import AutoModel, AutoProcessor
from PIL import Image
import torch


def _l2_normalize(emb: torch.Tensor) -> torch.Tensor:
    return emb / emb.norm(dim=-1, keepdim=True)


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
        return _l2_normalize(self.model.get_image_features(**inputs))

    @torch.no_grad()
    def embed_text(self, text: str) -> torch.Tensor:
        inputs = self.processor(
            text=[text], return_tensors="pt", padding=True, truncation=True
        ).to(self.device)  # CLIP caps text at 77 tokens
        return _l2_normalize(self.model.get_text_features(**inputs))


class JinaBackend(Backend):
    def __init__(self, model_name: str, device: str, truncate_dim: int | None = None):
        super().__init__(model_name, device)
        self.truncate_dim = truncate_dim

    def load(self) -> None:
        self.model = (
            AutoModel.from_pretrained(self.model_name, trust_remote_code=True)
            .to(self.device)
            .eval()
        )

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
    def __init__(self, model: str, backend: type[Backend], device: str | None = None):
        self._model_name = model
        self._backend_cls = backend
        self._device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self._backend: Backend | None = None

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
