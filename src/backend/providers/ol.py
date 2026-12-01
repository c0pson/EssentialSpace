from providers.agent import Agent

import ollama


class OllamaProvider(Agent):
    def __init__(self, instruction: str, model: str):
        super().__init__(instruction)
        self._instruction = instruction
        self._model = model
        self._messages: list[dict] = []

    def start_note(self) -> None:
        self._messages = []

    def generate(self, prompt: str) -> str:
        messages = [
            {"role": "system", "content": self._instruction},
            *self._messages,
            {"role": "user", "content": prompt},
        ]
        response = ollama.chat(
            model=self._model,
            messages=messages,
            keep_alive="10m",
        )
        reply = response["message"]["content"]
        self._messages.append({"role": "user", "content": prompt})
        self._messages.append({"role": "assistant", "content": reply})
        return reply
