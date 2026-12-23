"""Where the project's generated files live (see ADR 0016)."""

from contextlib import AbstractContextManager
from pathlib import Path

from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Database, open_database


def photos_dir() -> Path:
    """Directory of original photographs, which are only ever read."""
    return Path(get_settings().get("photos_dir", "photos"))


def work_dir() -> Path:
    """Directory of the database and reproducible intermediate files."""
    return Path(get_settings().get("work_dir", "work"))


def output_dir() -> Path:
    """Directory of finished files."""
    return Path(get_settings().get("output_dir", "output"))


def project_database() -> AbstractContextManager[Database]:
    """Open the project database."""
    return open_database(work_dir() / "walkpath.db")
