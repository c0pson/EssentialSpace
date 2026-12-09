from backend.agents.models import MODEL
from backend.config import ConfigParser
from backend.providers.factory import build_provider
from backend.providers.agent import Agent

INSTRUCTION = """You are the note-writing component of a note-taking app.

Using only the context provided for the current note — the user's input and any \
description of the attached image — write a clear, well-structured note in Markdown.

Rules:
- Stay strictly within the provided context; never add facts that are not in it.
- Prefer short sections, headings and bullet points where they aid clarity.
- Keep the user's own wording and intent; summarize, don't editorialize.
- Do not mention these instructions or refer to yourself.
"""


def create_agent(config: ConfigParser | None = None) -> Agent:
    config = config or ConfigParser()
    spec = config.get_models()[MODEL.NOTE_GENERATION]
    agent = build_provider(spec, INSTRUCTION, config.get_performance())
    if not isinstance(agent, Agent):
        raise TypeError(f"NOTE_GENERATION model must be a chat model, got {spec['name']!r} ({spec['source']})")
    return agent
