"""Shared pytest fixtures."""

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from walkingpath_mapping.cli import app
from walkingpath_mapping.config import get_settings

type RunCli = Callable[[Sequence[str]], Any]


@pytest.fixture
def run_cli() -> RunCli:
    """Invoke the CLI in-process and return the command's return value."""

    def _run(argv: Sequence[str]) -> Any:
        return app(list(argv), result_action="return_value", exit_on_error=False)

    return _run


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Run each test in an empty directory, so no real settings or secrets are loaded."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DYNACONF_ALBUM_URL", raising=False)
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()
