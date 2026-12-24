"""The SQLite project database (see ADR 0016)."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from enum import StrEnum
from pathlib import Path
from typing import Literal

from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.metadata import PhotoMetadata


class Status(StrEnum):
    """Where a photograph is in the workflow."""

    INDEXED = "indexed"
    AWAITING_PROCESSING = "awaiting processing"
    PROCESSING = "processing"
    AWAITING_REVIEW = "awaiting review"
    APPROVED = "approved"
    REJECTED = "rejected"
    FAILED = "failed"


@dataclass(frozen=True)
class Photograph(PhotoMetadata):
    """An indexed photograph."""

    id: int = 0
    processing_status: Status = Status.INDEXED

    @property
    def stem(self) -> str:
        """A unique, readable name for this photograph's output files."""
        return f"{Path(self.filename).stem}-{self.checksum[:8]}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS photographs (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    source_path TEXT NOT NULL UNIQUE,
    checksum TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    orientation INTEGER NOT NULL,
    latitude REAL,
    longitude REAL,
    altitude REAL,
    capture_datetime TEXT,
    camera_make TEXT,
    camera_model TEXT,
    processing_status TEXT NOT NULL DEFAULT 'indexed'
);
"""

_METADATA_COLUMNS = tuple(field.name for field in fields(PhotoMetadata))


class Database:
    """Typed access to the project database."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)

    def save_metadata(self, metadata: PhotoMetadata) -> Literal["added", "updated", "unchanged"]:
        """Record a photograph, returning to the first status if its content changed."""
        values = asdict(metadata)
        with self.connection:
            row = self.connection.execute(
                "SELECT * FROM photographs WHERE source_path = ?", (metadata.source_path,)
            ).fetchone()
            if row is None:
                row = self._moved_from(metadata.checksum)
            if row is None:
                names = ", ".join(_METADATA_COLUMNS)
                marks = ", ".join(f":{c}" for c in _METADATA_COLUMNS)
                self.connection.execute(
                    f"INSERT INTO photographs ({names}) VALUES ({marks})", values
                )
                return "added"
            if all(row[c] == values[c] for c in _METADATA_COLUMNS):
                return "unchanged"
            status = (
                row["processing_status"]
                if row["checksum"] == metadata.checksum
                else Status.INDEXED.value
            )
            assignments = ", ".join(f"{c} = :{c}" for c in _METADATA_COLUMNS)
            self.connection.execute(
                f"UPDATE photographs SET {assignments}, processing_status = :status WHERE id = :id",
                {**values, "status": status, "id": row["id"]},
            )
            return "updated"

    def _moved_from(self, checksum: str) -> sqlite3.Row | None:
        """Return the record of the same photograph if its old file is gone."""
        rows: list[sqlite3.Row] = self.connection.execute(
            "SELECT * FROM photographs WHERE checksum = ?", (checksum,)
        ).fetchall()
        for row in rows:
            if not Path(row["source_path"]).exists():
                return row
        return None

    def photographs(self) -> list[Photograph]:
        """Return every photograph in capture order."""
        rows = self.connection.execute(
            "SELECT * FROM photographs ORDER BY capture_datetime IS NULL, capture_datetime, id"
        )
        return [_photograph(row) for row in rows]

    def photograph(self, name: str) -> Photograph:
        """Return one photograph by file name or id."""
        rows = self.connection.execute(
            "SELECT * FROM photographs WHERE filename = ? OR CAST(id AS TEXT) = ?", (name, name)
        ).fetchall()
        if len(rows) != 1:
            problem = "is not indexed" if not rows else "is ambiguous; use its id"
            raise WalkingPathError(f"{name} {problem}. See 'walkpath photos list'.")
        return _photograph(rows[0])

    def set_status(self, photograph_id: int, status: Status) -> None:
        """Change a photograph's status."""
        with self.connection:
            self.connection.execute(
                "UPDATE photographs SET processing_status = ? WHERE id = ?",
                (status.value, photograph_id),
            )


def _photograph(row: sqlite3.Row) -> Photograph:
    values = {c: row[c] for c in _METADATA_COLUMNS}
    return Photograph(**values, id=row["id"], processing_status=Status(row["processing_status"]))


@contextmanager
def open_database(path: Path) -> Iterator[Database]:
    """Open the project database, creating it if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        yield Database(connection)
    finally:
        connection.close()
