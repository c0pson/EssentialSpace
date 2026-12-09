from backend.agents.models import MODEL
from backend.config import ConfigParser
from backend.providers.factory import build_provider
from backend.providers.agent import Agent

INSTRUCTION = """You are the vision component of a note-taking app.

You are given a single image that the user is turning into a note. Describe \
only what is actually visible in it: transcribe any text verbatim, and note \
diagrams, tables, objects, people, layout and data as they appear.

Rules:
- Be factual and concise.
- Do not speculate about anything that is not shown.
- Do not add commentary, opinions or invented details.
- Output plain text only; another model will use it as context to write the note.
"""


def create_agent(config: ConfigParser | None = None) -> Agent:
    config = config or ConfigParser()
    spec = config.get_models()[MODEL.VISION]
    agent = build_provider(spec, INSTRUCTION, config.get_performance())
    if not isinstance(agent, Agent):
        raise TypeError(f"VISION model must be a chat model, got {spec['name']!r} ({spec['source']})")
    return agent
