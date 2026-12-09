from dataclasses import dataclass
import io
import sys

from PIL import Image

from backend.config import ConfigParser
from backend.database.database import NoteDatabase

import backend.agents.note_generator as note_generator
import backend.agents.matcher as matcher
import backend.agents.vision as vision
from backend.agents.tagger import Tagger


@dataclass(frozen=True)
class NoteResult:
    note: str               # generated Markdown note
    image_description: str  # what the vision model saw in the screenshot
    relevance: float        # image <-> note similarity, 0-100 %
    tag: str | None         # topic tag from the tagger agent
    note_id: int            # row id in the notes database


def _to_png_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    return buffer.getvalue()


def _build_note_prompt(user_note: str, image_description: str) -> str:
    return (
        "User's input:\n"
        f"{user_note.strip() or '(none)'}\n\n"
        "Description of the attached image:\n"
        f"{image_description.strip() or '(none)'}"
    )


def process(image: Image.Image, user_note: str, config_parser: ConfigParser | None = None,
            database: NoteDatabase | None = None) -> NoteResult:
    config_parser = config_parser or ConfigParser()
    database = database or NoteDatabase()

    matcher_agent = matcher.create_agent(config_parser)
    vision_agent = vision.create_agent(config_parser)
    note_generator_agent = note_generator.create_agent(config_parser)

    # Downscaled for the vision model: far less GPU work, still readable (the stored screenshot stays full size).
    vision_image = image.copy()
    side = config_parser.get_performance().image_max_side
    vision_image.thumbnail((side, side), Image.Resampling.LANCZOS)
    image_description = vision_agent.generate("Describe this image.", images=[_to_png_bytes(vision_image)])

    note = note_generator_agent.generate(_build_note_prompt(user_note, image_description))

    relevance = matcher_agent.correlate_percent(image, note)

    try:
        tag = Tagger(database, config=config_parser).tag(note)
    except Exception as error:  # a missing tag must never cost the user their note
        print(f"Tagging failed: {error}", file=sys.stderr)
        tag = None

    note_id = database.add_note(image, user_note, note, image_description, relevance, tag=tag)
    return NoteResult(note=note, image_description=image_description, relevance=relevance, tag=tag,
                      note_id=note_id)
