"""Shared pytest fixtures."""

from collections.abc import Callable, Sequence
from typing import Any

import pytest

from walkingpath_mapping.cli import app

type RunCli = Callable[[Sequence[str]], Any]


@pytest.fixture
def run_cli() -> RunCli:
    """Invoke the CLI in-process and return the command's return value."""

    def _run(argv: Sequence[str]) -> Any:
        return app(list(argv), result_action="return_value", exit_on_error=False)

    return _run
