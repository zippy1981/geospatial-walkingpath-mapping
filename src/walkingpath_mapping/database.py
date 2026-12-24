"""The SQLite project database (see ADR 0016)."""

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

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
    heading REAL,
    processing_status TEXT NOT NULL DEFAULT 'indexed'
);
CREATE TABLE IF NOT EXISTS processing_runs (
    id INTEGER PRIMARY KEY,
    photograph_id INTEGER NOT NULL REFERENCES photographs (id),
    model_versions TEXT NOT NULL,
    configuration TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL,
    error_message TEXT
);
CREATE TABLE IF NOT EXISTS masks (
    id INTEGER PRIMARY KEY,
    photograph_id INTEGER NOT NULL REFERENCES photographs (id),
    mask_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    revision INTEGER NOT NULL,
    edited INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (photograph_id, mask_type, revision)
);
CREATE TABLE IF NOT EXISTS scenes (
    photograph_id INTEGER PRIMARY KEY REFERENCES photographs (id),
    settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bollard_placements (
    id INTEGER PRIMARY KEY,
    photograph_id INTEGER NOT NULL REFERENCES photographs (id),
    bollard_model TEXT NOT NULL,
    x REAL NOT NULL,
    y REAL NOT NULL,
    scale REAL NOT NULL,
    rotation REAL NOT NULL,
    z_order INTEGER NOT NULL,
    collapsed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS surfaces (
    photograph_id INTEGER PRIMARY KEY REFERENCES photographs (id),
    label TEXT NOT NULL,
    score REAL NOT NULL,
    edited INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wooden_parts (
    photograph_id INTEGER NOT NULL REFERENCES photographs (id),
    number INTEGER NOT NULL,
    kind TEXT NOT NULL,
    box TEXT NOT NULL,
    score REAL NOT NULL,
    marked INTEGER NOT NULL,
    bands INTEGER NOT NULL,
    edited INTEGER NOT NULL,
    PRIMARY KEY (photograph_id, number)
);
CREATE TABLE IF NOT EXISTS descriptions (
    photograph_id INTEGER PRIMARY KEY REFERENCES photographs (id),
    text TEXT NOT NULL,
    edited INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exports (
    id INTEGER PRIMARY KEY,
    photograph_id INTEGER NOT NULL REFERENCES photographs (id),
    xcf_path TEXT NOT NULL,
    preview_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

_METADATA_COLUMNS = tuple(field.name for field in fields(PhotoMetadata))
# Columns added after a table was first created: table, column and its definition.
_ADDED_COLUMNS = [
    ("bollard_placements", "collapsed", "INTEGER NOT NULL DEFAULT 0"),
    ("photographs", "heading", "REAL"),
]


class Database:
    """Typed access to the project database."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        for table, column, definition in _ADDED_COLUMNS:
            existing = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                with connection:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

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

    def record_mask(
        self, photograph_id: int, mask_type: str, path: Path, *, edited: bool = False
    ) -> None:
        """Record a new revision of a mask."""
        with self.connection:
            self.connection.execute(
                """
                INSERT INTO masks
                    (photograph_id, mask_type, file_path, revision, edited, created_at)
                SELECT ?, ?, ?, COALESCE(MAX(revision), 0) + 1, ?, ? FROM masks
                WHERE photograph_id = ? AND mask_type = ?
                """,
                (photograph_id, mask_type, str(path), edited, _now(), photograph_id, mask_type),
            )

    def has_edited_masks(self, photograph_id: int, mask_types: Iterable[str] | None = None) -> bool:
        """Whether the newest revision of any of the photograph's masks was made by hand.

        ``mask_types`` limits the question to those kinds of mask.
        """
        kinds = None if mask_types is None else list(mask_types)
        only = "" if kinds is None else f" AND mask_type IN ({', '.join('?' * len(kinds))})"
        row = self.connection.execute(
            f"""
            SELECT MAX(edited) FROM masks AS m WHERE photograph_id = ?{only} AND revision =
                (SELECT MAX(revision) FROM masks
                 WHERE photograph_id = m.photograph_id AND mask_type = m.mask_type)
            """,
            (photograph_id, *(kinds or [])),
        ).fetchone()
        return bool(row[0])

    def surface(self, photograph_id: int) -> dict[str, Any] | None:
        """Return what the sign stands on, if that was found or set."""
        row = self.connection.execute(
            "SELECT label, score, edited FROM surfaces WHERE photograph_id = ?", (photograph_id,)
        ).fetchone()
        return {**dict(row), "edited": bool(row["edited"])} if row else None

    def save_surface(
        self, photograph_id: int, label: str, score: float, *, edited: bool = False
    ) -> None:
        """Record what the sign stands on."""
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO surfaces VALUES (?, ?, ?, ?, ?)",
                (photograph_id, label, score, edited, _now()),
            )

    def descriptions(self) -> dict[int, str]:
        """Where each described photograph was taken, by photograph id."""
        rows = self.connection.execute("SELECT photograph_id, text FROM descriptions")
        return {row["photograph_id"]: row["text"] for row in rows}

    def description_edited(self, photograph_id: int) -> bool:
        """Whether the photograph's description was written by hand."""
        row = self.connection.execute(
            "SELECT edited FROM descriptions WHERE photograph_id = ?", (photograph_id,)
        ).fetchone()
        return bool(row and row["edited"])

    def save_description(self, photograph_id: int, text: str, *, edited: bool = False) -> None:
        """Record where the photograph was taken. An empty text removes the description."""
        with self.connection:
            if not text.strip():
                self.connection.execute(
                    "DELETE FROM descriptions WHERE photograph_id = ?", (photograph_id,)
                )
                return
            self.connection.execute(
                "INSERT OR REPLACE INTO descriptions VALUES (?, ?, ?, ?)",
                (photograph_id, text.strip(), edited, _now()),
            )

    def wooden_parts(self, photograph_id: int) -> list[dict[str, Any]]:
        """Return the wooden posts and rails found by the path, numbered from 1.

        ``marked`` says whether one already has a reflective marker, ``bands`` whether it
        gets bands in the proposal, and ``edited`` whether ``bands`` was set by hand.
        """
        rows = self.connection.execute(
            "SELECT number, kind, box, score, marked, bands, edited FROM wooden_parts "
            "WHERE photograph_id = ? ORDER BY number",
            (photograph_id,),
        ).fetchall()
        return [
            {
                **dict(row),
                "box": tuple(json.loads(row["box"])),
                "marked": bool(row["marked"]),
                "bands": bool(row["bands"]),
                "edited": bool(row["edited"]),
            }
            for row in rows
        ]

    def save_wooden_parts(self, photograph_id: int, parts: Iterable[dict[str, Any]]) -> None:
        """Replace the wooden parts found in a photograph; each gets bands unless marked."""
        with self.connection:
            self.connection.execute(
                "DELETE FROM wooden_parts WHERE photograph_id = ?", (photograph_id,)
            )
            self.connection.executemany(
                "INSERT INTO wooden_parts VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                [
                    (
                        photograph_id,
                        number,
                        part["kind"],
                        json.dumps(list(part["box"])),
                        part["score"],
                        part["marked"],
                        not part["marked"],
                    )
                    for number, part in enumerate(parts, start=1)
                ],
            )

    def set_bands(self, photograph_id: int, number: int, bands: bool) -> None:
        """Choose by hand whether a wooden part gets reflective bands."""
        with self.connection:
            self.connection.execute(
                "UPDATE wooden_parts SET bands = ?, edited = 1 "
                "WHERE photograph_id = ? AND number = ?",
                (bands, photograph_id, number),
            )

    def scene(self, photograph_id: int) -> dict[str, Any] | None:
        """Return the settings shared by a photograph's bollards, if they were saved."""
        row = self.connection.execute(
            "SELECT settings FROM scenes WHERE photograph_id = ?", (photograph_id,)
        ).fetchone()
        return dict(json.loads(row["settings"])) if row else None

    def placements(self, photograph_id: int) -> list[dict[str, Any]]:
        """Return the position of each of a photograph's bollards."""
        rows = self.connection.execute(
            """
            SELECT x, y, scale, rotation, z_order, collapsed FROM bollard_placements
            WHERE photograph_id = ? ORDER BY id
            """,
            (photograph_id,),
        )
        return [{**dict(row), "collapsed": bool(row["collapsed"])} for row in rows]

    def bollard_model(self, photograph_id: int) -> str | None:
        """Return the name of the bollard model a photograph's bollards were placed as."""
        row = self.connection.execute(
            "SELECT bollard_model FROM bollard_placements WHERE photograph_id = ? LIMIT 1",
            (photograph_id,),
        ).fetchone()
        return str(row[0]) if row else None

    def save_composition(
        self,
        photograph_id: int,
        scene: dict[str, Any],
        placements: list[dict[str, Any]],
        bollard_model: str,
    ) -> None:
        """Replace a photograph's scene and bollards."""
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO scenes VALUES (?, ?)", (photograph_id, json.dumps(scene))
            )
            self.connection.execute(
                "DELETE FROM bollard_placements WHERE photograph_id = ?", (photograph_id,)
            )
            self.connection.executemany(
                """
                INSERT INTO bollard_placements
                    (photograph_id, bollard_model, x, y, scale, rotation, z_order, collapsed)
                VALUES (:photograph_id, :bollard_model, :x, :y, :scale, :rotation, :z_order,
                    :collapsed)
                """,
                [
                    {**p, "photograph_id": photograph_id, "bollard_model": bollard_model}
                    for p in placements
                ],
            )

    def record_export(self, photograph_id: int, xcf: Path, preview: Path) -> None:
        """Record that a photograph's finished files were made."""
        with self.connection:
            self.connection.execute(
                "INSERT INTO exports (photograph_id, xcf_path, preview_path, created_at) "
                "VALUES (?, ?, ?, ?)",
                (photograph_id, str(xcf), str(preview), _now()),
            )

    @contextmanager
    def processing_run(
        self, photograph_id: int, model_versions: dict[str, Any], configuration: dict[str, Any]
    ) -> Iterator[None]:
        """Record a processing run, and set the photograph's status to match its outcome."""
        self.set_status(photograph_id, Status.PROCESSING)
        with self.connection:
            run_id = self.connection.execute(
                """
                INSERT INTO processing_runs
                    (photograph_id, model_versions, configuration, started_at, status)
                VALUES (?, ?, ?, ?, 'processing')
                """,
                (photograph_id, json.dumps(model_versions), json.dumps(configuration), _now()),
            ).lastrowid
        try:
            yield
        except Exception as exc:
            self._finish_run(run_id, "failed", str(exc) or type(exc).__name__)
            self.set_status(photograph_id, Status.FAILED)
            raise
        self._finish_run(run_id, "completed", None)
        self.set_status(photograph_id, Status.AWAITING_REVIEW)

    def _finish_run(self, run_id: int | None, status: str, error: str | None) -> None:
        with self.connection:
            self.connection.execute(
                """
                UPDATE processing_runs SET completed_at = ?, status = ?, error_message = ?
                WHERE id = ?
                """,
                (_now(), status, error, run_id),
            )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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
