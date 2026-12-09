from collections.abc import Iterator
from dataclasses import dataclass, fields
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
    TAGGER = "tagger"

@dataclass(frozen=True)
class Model:
    name: str
    source: SOURCE

@dataclass(frozen=True)
class Models:
    matcher: Model
    vision: Model
    note_generation: Model
    tagger: Model

    def __iter__(self) -> Iterator[Model]:
        return (getattr(self, field.name) for field in fields(self))

    @classmethod
    def from_config(cls, model_specs: dict) -> "Models":
        return cls(**{
            key: Model(name=model_specs[key]["name"], source=SOURCE(model_specs[key]["source"]))
            for key in MODEL
        })
