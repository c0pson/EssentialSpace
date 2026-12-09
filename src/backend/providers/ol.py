from collections.abc import Callable
from typing import Any

from backend.providers.agent import Agent

import ollama


class OllamaProvider(Agent):
    def __init__(self, instruction: str, model: str, options: dict | None = None):
        super().__init__(instruction)
        self._instruction = instruction
        self._model = model
        self._options = options or None  # e.g. num_gpu / num_thread / num_batch from the performance profile
        self._messages: list[dict] = []

    def start_note(self) -> None:
        self._messages = []

    # Safety net against a model that keeps calling tools instead of answering.
    MAX_TOOL_ROUNDS = 4

    def generate(self, prompt: str, images: list[bytes] | None = None,
                 tools: list[Callable[..., Any]] | None = None,
                 call_first: list[Callable[..., Any]] | None = None) -> str:
        """Chat once; with tools, let the model call them (Python functions) before it answers.

        call_first: argument-less tools run up front and shown to the model as calls it already
        made. Ollama can't force a tool call, and small models often skip one they should make.
        """
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._instruction},
            *self._messages,
            {"role": "user", "content": prompt, **({"images": images} if images else {})},
        ]
        by_name = {tool.__name__: tool for tool in [*(tools or []), *(call_first or [])]}
        for tool in call_first or []:
            messages.append({"role": "assistant", "content": "",
                             "tool_calls": [{"function": {"name": tool.__name__, "arguments": {}}}]})
            messages.append({"role": "tool", "content": str(tool()), "tool_name": tool.__name__})
        for _ in range(self.MAX_TOOL_ROUNDS + 1):
            response = ollama.chat(
                model=self._model,
                messages=messages,
                tools=list(by_name.values()) or None,
                options=self._options,
                keep_alive="10m",
            )
            message = response.message
            calls = [(call.function.name, call.function.arguments or {}) for call in message.tool_calls or []]
            if not calls:
                # Small models sometimes write a tool's name as their answer instead of calling it.
                written = (message.content or "").strip().strip("`").removesuffix("()")
                if written not in by_name:
                    break
                calls = [(written, {})]
            messages.append(message)
            for name, arguments in calls:
                tool = by_name.get(name)
                try:
                    result = tool(**arguments) if tool else f"Unknown tool {name!r}."
                except Exception as error:  # report back to the model instead of crashing
                    result = f"Tool error: {error}"
                messages.append({"role": "tool", "content": str(result), "tool_name": name})
        reply = message.content or ""
        self._messages.append({"role": "user", "content": prompt})
        self._messages.append({"role": "assistant", "content": reply})
        return reply
