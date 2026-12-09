"""Tagger agent: gives each note one short topic tag, reusing existing tags where they fit.

The model gets a tool, get_existing_tags, so it can look at the tags already in the
database before deciding, which keeps the tag list small and consistent.
"""
from collections.abc import Callable
import re

from backend.agents.models import MODEL
from backend.config import ConfigParser
from backend.database.database import NoteDatabase
from backend.providers.agent import Agent
from backend.providers.factory import build_provider

INSTRUCTION = """You are the tagging component of a note-taking app.

Give the note you are shown exactly one short topic tag.

Steps:
1. Look at the tags already in use (the result of get_existing_tags).
2. If one of them fits the note's main topic, reuse it exactly as written.
3. Only if none fits, make up a new one.

A tag is one or two lowercase words joined by a hyphen, naming a broad topic \
(for example: shopping, work, health, finance, travel, side-project) rather than \
something specific to this one note.

Reply with the tag only: no "#", no quotes, no explanation.
"""

MAX_TAG_LENGTH = 32
_NOT_TAG_CHARS = re.compile(r"[^\w-]+")


def normalize_tag(text: str) -> str | None:
    """Clean a model reply into a tag: first line, lowercase, words joined by '-'."""
    line = next((line for line in text.strip().splitlines() if line.strip()), "")
    line = line.strip().strip("\"'`*#.").lower()
    line = line.removeprefix("tag:").strip()
    tag = _NOT_TAG_CHARS.sub("-", line).strip("-_")
    tag = re.sub(r"-{2,}", "-", tag)[:MAX_TAG_LENGTH].strip("-")
    return tag or None


def create_agent(config: ConfigParser | None = None) -> Agent:
    config = config or ConfigParser()
    spec = config.get_models()[MODEL.TAGGER]
    agent = build_provider(spec, INSTRUCTION, config.get_performance())
    if not isinstance(agent, Agent):
        raise TypeError(f"TAGGER model must be a chat model, got {spec['name']!r} ({spec['source']})")
    return agent


class Tagger:
    def __init__(self, database: NoteDatabase, agent: Agent | None = None, config: ConfigParser | None = None):
        self.database = database
        self.agent = agent or create_agent(config)

    def existing_tags_tool(self):
        """The tool handed to the model, bound to this database."""
        database = self.database

        def get_existing_tags() -> str:
            """Get the tags already used in the user's notes, most used first.

            Returns:
                One tag per line with how many notes use it, or a message that there are no tags yet.
            """
            tags = database.tags()
            if not tags:
                return "There are no tags yet."
            return "\n".join(f"{tag} ({count} notes)" for tag, count in tags)

        return get_existing_tags

    def tag(self, note: str) -> str | None:
        """Choose a tag for a note's text; None if the model gave nothing usable."""
        if hasattr(self.agent, "start_note"):
            self.agent.start_note()  # fresh chat per note, so it looks up the current tags every time
        tool = self.existing_tags_tool()
        # call_first: the lookup always happens (Ollama can't force a tool call); the model may call it again.
        reply = self.agent.generate(f"Note:\n\n{note.strip()}", tools=[tool], call_first=[tool])
        return normalize_tag(reply)


def tag_untagged(database: NoteDatabase, tagger: Tagger | None = None,
                 report: Callable[[int, int, str | None], None] | None = None) -> int:
    """Tag every note that has no tag yet (older notes, or ones whose tagging failed).

    Oldest first, storing each tag before the next note, so later notes can reuse the
    tags earlier ones introduced. Returns how many notes got a tag.
    """
    pending = database.untagged()
    if not pending:
        return 0
    tagger = tagger or Tagger(database)
    tagged = 0
    for done, (note_id, text) in enumerate(pending, start=1):
        tag = tagger.tag(text)
        if tag and database.set_tag(note_id, tag):
            tagged += 1
        if report:
            report(done, len(pending), tag)
    return tagged


def main() -> None:
    database = NoteDatabase()
    count = tag_untagged(database, report=lambda done, total, tag: print(f"[{done}/{total}] {tag}"))
    print(f"Tagged {count} note(s).")


if __name__ == "__main__":
    main()
