from collections.abc import Callable
from typing import Any
from abc import ABC, abstractmethod

class Agent(ABC):
    def __init__(self, instruction: str):
        super().__init__()

    @abstractmethod
    def generate(self, prompt: str, images: list[bytes] | None = None,
                 tools: list[Callable[..., Any]] | None = None,
                 call_first: list[Callable[..., Any]] | None = None) -> str: ...
