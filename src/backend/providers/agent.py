from abc import ABC, abstractmethod

class Agent(ABC):
    def __init__(self, instruction: str):
        super().__init__()

    @abstractmethod
    def generate(self, prompt: str) -> str: ...
