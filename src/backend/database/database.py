"""SQLite storage for generated notes and their screenshots."""
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import sqlite3
import io

from PIL import Image

from backend.paths import database_file


_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at        TEXT    NOT NULL,
    user_input        TEXT    NOT NULL,
    note              TEXT    NOT NULL,
    image_description TEXT    NOT NULL,
    relevance         REAL    NOT NULL,
    image             BLOB    NOT NULL,  -- screenshot as PNG bytes
    done              INTEGER NOT NULL DEFAULT 0,
    thumbnail         BLOB,              -- small JPEG preview, made from image on demand
    tag               TEXT               -- one topic tag chosen by the tagger agent, or NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_created_at ON notes (created_at);
"""

# Columns added after the first release, applied to existing databases on open.
_MIGRATIONS = {
    "done": "ALTER TABLE notes ADD COLUMN done INTEGER NOT NULL DEFAULT 0",
    "thumbnail": "ALTER TABLE notes ADD COLUMN thumbnail BLOB",
    "tag": "ALTER TABLE notes ADD COLUMN tag TEXT",
}

THUMBNAIL_SIZE = (384, 384)

_LIST_COLUMNS = "id, created_at, user_input, note, image_description, relevance, done, tag"


@dataclass(frozen=True)
class StoredNote:
    id: int
    created_at: datetime
    user_input: str
    note: str
    image_description: str
    relevance: float
    done: bool = False
    tag: str | None = None
    image_png: bytes | None = None

    def image(self) -> Image.Image | None:
        if self.image_png is None:
            return None
        with Image.open(io.BytesIO(self.image_png)) as img:
            return img.convert("RGB")


class NoteDatabase:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else database_file()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(notes)")}
            for column, statement in _MIGRATIONS.items():
                if column not in columns:
                    conn.execute(statement)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_tag ON notes (tag)")

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _to_png(image: Image.Image) -> bytes:
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="PNG")
        return buffer.getvalue()

    @staticmethod
    def _to_thumbnail(image: Image.Image) -> bytes:
        thumb = image.convert("RGB")
        thumb.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        thumb.save(buffer, format="JPEG", quality=85)
        return buffer.getvalue()

    @staticmethod
    def _row_to_note(row: sqlite3.Row) -> StoredNote:
        return StoredNote(
            id=row["id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            user_input=row["user_input"],
            note=row["note"],
            image_description=row["image_description"],
            relevance=row["relevance"],
            done=bool(row["done"]),
            tag=row["tag"],
            image_png=row["image"] if "image" in row.keys() else None,
        )

    def add_note(self, image: Image.Image, user_input: str, note: str, image_description: str, relevance: float,
                 tag: str | None = None) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO notes (created_at, user_input, note, image_description, relevance, image, thumbnail, tag) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (datetime.now().isoformat(timespec="seconds"), user_input, note,
                 image_description, relevance, self._to_png(image), self._to_thumbnail(image), tag),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def get_note(self, note_id: int) -> StoredNote | None:
        """Fetch one note, including its screenshot."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return self._row_to_note(row) if row else None

    def thumbnail(self, note_id: int) -> bytes | None:
        """Small JPEG preview of a note's screenshot; generated and stored on first use for older notes."""
        with self._connect() as conn:
            row = conn.execute("SELECT thumbnail FROM notes WHERE id = ?", (note_id,)).fetchone()
            if row is None:
                return None
            if row["thumbnail"] is not None:
                return row["thumbnail"]
            image = conn.execute("SELECT image FROM notes WHERE id = ?", (note_id,)).fetchone()["image"]
            with Image.open(io.BytesIO(image)) as img:
                thumb = self._to_thumbnail(img)
            conn.execute("UPDATE notes SET thumbnail = ? WHERE id = ?", (thumb, note_id))
            return thumb

    def counts(self) -> tuple[int, int, int]:
        """(all, open, done) note counts."""
        with self._connect() as conn:
            total, done = conn.execute("SELECT COUNT(*), COALESCE(SUM(done), 0) FROM notes").fetchone()
        return total, total - done, done

    def exists(self, note_id: int) -> bool:
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM notes WHERE id = ?", (note_id,)).fetchone() is not None

    def list_notes(self, limit: int | None = 50, offset: int = 0, done: bool | None = None,
                   tag: str | None = None) -> list[StoredNote]:
        """Newest notes first, without screenshots (fetch those with get_note).

        done=None lists all notes, True only done ones, False only open ones; tag limits to one tag;
        limit=None means no limit.
        """
        return self._select("1", (), limit, offset, done, tag)

    def search_notes(self, text: str, limit: int | None = 50, done: bool | None = None,
                     tag: str | None = None) -> list[StoredNote]:
        """Case-insensitive substring search over note text, user input and tag."""
        pattern = f"%{text}%"
        return self._select("(note LIKE ? OR user_input LIKE ? OR tag LIKE ?)", (pattern, pattern, pattern),
                            limit, 0, done, tag)

    def _select(self, where: str, params: tuple, limit: int | None, offset: int,
                done: bool | None, tag: str | None = None) -> list[StoredNote]:
        if done is not None:
            where += " AND done = ?"
            params += (int(done),)
        if tag is not None:
            where += " AND tag = ?"
            params += (tag,)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {_LIST_COLUMNS} FROM notes WHERE {where} "
                "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, -1 if limit is None else limit, offset),
            ).fetchall()
        return [self._row_to_note(row) for row in rows]

    def tags(self) -> list[tuple[str, int]]:
        """Tags in use with how many notes carry each, most used first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT tag, COUNT(*) AS n FROM notes WHERE tag IS NOT NULL AND tag != '' "
                "GROUP BY tag ORDER BY n DESC, tag COLLATE NOCASE"
            ).fetchall()
        return [(row["tag"], row["n"]) for row in rows]

    def untagged(self) -> list[tuple[int, str]]:
        """(id, note text) of notes without a tag, oldest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, note FROM notes WHERE tag IS NULL OR tag = '' ORDER BY created_at, id"
            ).fetchall()
        return [(row["id"], row["note"]) for row in rows]

    def set_tag(self, note_id: int, tag: str | None) -> bool:
        """Set (or clear with None) a note's tag; returns True if the note exists."""
        with self._connect() as conn:
            return conn.execute("UPDATE notes SET tag = ? WHERE id = ?", (tag or None, note_id)).rowcount > 0

    def update_note(self, note_id: int, note: str) -> bool:
        """Replace a note's text; returns True if the note exists."""
        with self._connect() as conn:
            return conn.execute("UPDATE notes SET note = ? WHERE id = ?", (note, note_id)).rowcount > 0

    def set_done(self, note_id: int, done: bool = True) -> bool:
        """Mark a note as done (or not); returns True if the note exists."""
        with self._connect() as conn:
            return conn.execute("UPDATE notes SET done = ? WHERE id = ?", (int(done), note_id)).rowcount > 0

    def delete_note(self, note_id: int) -> bool:
        with self._connect() as conn:
            return conn.execute("DELETE FROM notes WHERE id = ?", (note_id,)).rowcount > 0
