from typing import TYPE_CHECKING

from backend.providers.hf import ClipBackend, HuggingFaceProvider, JinaBackend
from backend.agents.models import BACKEND, SOURCE
from backend.providers.ol import OllamaProvider
from backend.performance import Profile, profile

if TYPE_CHECKING:
    from backend.providers.agent import Agent
    from backend.providers.hf import HuggingFaceProvider


def build_provider(spec: dict, instruction: str = "", performance: Profile | None = None) -> "Agent | HuggingFaceProvider":
    source = SOURCE(spec["source"])
    performance = performance or profile(None)

    if source == SOURCE.OLLAMA:
        return OllamaProvider(instruction=instruction, model=spec["name"],
                              options=performance.ollama_options(spec["name"]))

    if source == SOURCE.HUGGING_FACE:
        backend_cls = {BACKEND.CLIP: ClipBackend, BACKEND.JINA: JinaBackend}[BACKEND(spec["backend"])]
        return HuggingFaceProvider(model=spec["name"], backend=backend_cls,
                                   device="cpu" if performance.matcher_on_cpu else None,
                                   num_threads=performance.num_thread())

    raise ValueError(f"Unsupported source: {source!r}")
