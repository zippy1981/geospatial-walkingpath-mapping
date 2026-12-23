"""Tests for the root ``walkpath`` command."""

import runpy
import sys

import pytest

from tests.conftest import RunCli
from walkingpath_mapping import __version__
from walkingpath_mapping.cli import main
from walkingpath_mapping.errors import WalkingPathError


def _app_raising(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise exc

    monkeypatch.setattr("walkingpath_mapping.cli.app", fail)


def test_version_flag(run_cli: RunCli, capsys: pytest.CaptureFixture[str]) -> None:
    run_cli(["--version"])
    assert capsys.readouterr().out.strip() == __version__


def test_help(run_cli: RunCli, capsys: pytest.CaptureFixture[str]) -> None:
    run_cli(["--help"])
    assert "walkpath" in capsys.readouterr().out


def test_python_dash_m(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sys, "argv", ["walkpath", "--version"])
    with pytest.raises(SystemExit) as exc_info:
        runpy.run_module("walkingpath_mapping", run_name="__main__")
    assert exc_info.value.code == 0
    assert capsys.readouterr().out.strip() == __version__


def test_unknown_command_fails() -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["no-such-command"])
    assert exc_info.value.code != 0


def test_main_reports_errors_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _app_raising(monkeypatch, WalkingPathError("something is not set"))
    with pytest.raises(SystemExit) as exc_info:
        main([])
    assert exc_info.value.code == 1
    assert capsys.readouterr().err == "Error: something is not set\n"


def test_main_reports_missing_file_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _app_raising(monkeypatch, FileNotFoundError(2, "No such file or directory", "missing.jpg"))
    with pytest.raises(SystemExit) as exc_info:
        main([])
    assert exc_info.value.code == 1
    assert capsys.readouterr().err == "Error: missing.jpg: No such file or directory\n"


def test_main_reraises_os_errors_without_a_file(monkeypatch: pytest.MonkeyPatch) -> None:
    _app_raising(monkeypatch, ConnectionError("network down"))
    with pytest.raises(ConnectionError):
        main([])
