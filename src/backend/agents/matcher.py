from backend.agents.models import MODEL
from backend.config import ConfigParser
from backend.providers.factory import build_provider
from backend.providers.hf import HuggingFaceProvider

# CLIP-family embedding model (e.g. Jina CLIP v2) scores image <-> note
# similarity via embeddings and takes no system prompt.
INSTRUCTION = ""


def create_agent(config: ConfigParser | None = None) -> HuggingFaceProvider:
    config = config or ConfigParser()
    spec = config.get_models()[MODEL.MATCHER]
    agent = build_provider(spec, INSTRUCTION, config.get_performance())
    if not isinstance(agent, HuggingFaceProvider):
        raise TypeError(f"MATCHER model must be a Hugging Face embedding model, got {spec['name']!r} ({spec['source']})")
    return agent
