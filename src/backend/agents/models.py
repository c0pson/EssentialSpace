from dataclasses import dataclass
from enum import StrEnum

class SOURCE(StrEnum):
    OLLAMA = "ollama"
    HUGGING_FACE = "hugging_face"

class BACKEND(StrEnum):
    CLIP = "clip"
    JINA = "jina"

class MODEL(StrEnum):
    MATCHER = "matcher"
    VISION = "vision"
    NOTE_GENERATION = "note_generation"

@dataclass(frozen=True)
class Model:
    name: str
    source: SOURCE

@dataclass(frozen=True)
class Models:
    image: Model
    image_text_context: Model
    notes: Model
