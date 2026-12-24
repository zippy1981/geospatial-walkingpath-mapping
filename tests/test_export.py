"""Tests for exporting GIMP files."""

import json
import os
import shlex
import sys
from pathlib import Path

import pytest
from PIL import Image

from tests.conftest import RunCli
from tests.photo_factory import make_photo
from tests.test_bollards import fake_blender  # noqa: F401
from walkingpath_mapping import gimp_export
from walkingpath_mapping.composition import Layer
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.database import Status
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.gimp_export import expected_tree, export_xcf, gimp_command
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import photo_files

# Stands in for GIMP: reports what the job asks for without making a real XCF file.
FAKE_GIMP = r"""
import ast, json, re, sys
from pathlib import Path
code = sys.argv[sys.argv.index("--batch") + 1]
job_file = ast.literal_eval(re.search(r"\{.*\}", code)[0])["JOB_FILE"]
job = json.loads(Path(job_file).read_text())
groups = {}
for item in job["layers"]:
    assert Path(item["path"]).exists()
    groups.setdefault(item["group"], []).insert(0, item["name"])
tree = [[g, n] for g, n in reversed(groups.items())] + ["Original Photograph"]
Path(job["output"]).write_bytes(b"gimp xcf")
Path(__file__).with_name("last-job.json").write_text(json.dumps(job))
Path(job["report"]).write_text(json.dumps({"size": SIZE, "layers": tree}))
"""


def fake_gimp(tmp_path: Path, size: tuple[int, int]) -> list[str]:
    script = tmp_path / "gimp.py"
    script.write_text(FAKE_GIMP.replace("SIZE", str(list(size))))
    return [sys.executable, str(script)]


def sample_layers() -> list[Layer]:
    return [
        Layer("Signage Removal", "Inpainted Background", Image.new("RGB", (60, 40)), (0, 0)),
        Layer("Bollards", "Bollard 01", Image.new("RGBA", (5, 20), "yellow"), (10, 10)),
        Layer("Bollards", "Bollard 02", Image.new("RGBA", (5, 20), "yellow"), (50, -5), 0.5),
    ]


TREE = [
    ["Bollards", ["Bollard 02", "Bollard 01"]],
    ["Signage Removal", ["Inpainted Background"]],
    "Original Photograph",
]


def test_expected_tree() -> None:
    assert expected_tree(sample_layers()) == TREE


@pytest.mark.usefixtures("fake_blender")
def test_export_approved_photographs(
    run_cli: RunCli, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DYNACONF_GIMP", json.dumps(fake_gimp(tmp_path, (600, 800))))
    get_settings.cache_clear()
    make_photo(tmp_path / "photos" / "a.jpg", size=(600, 800))
    make_photo(tmp_path / "photos" / "b.jpg", size=(600, 800), color="red")
    run_cli(["photos", "index"])
    with pytest.raises(WalkingPathError, match="No photograph is approved"):
        run_cli(["export", "xcf"])
    run_cli(["bollards", "place", "a.jpg", "0.5", "0.8"])
    with project_database() as database:
        photo = database.photograph("a.jpg")
        database.set_status(photo.id, Status.APPROVED)
    files = photo_files(photo, work_dir())
    files.directory.mkdir(parents=True)
    Image.new("RGB", (600, 800), "blue").save(files.inpainted)

    assert run_cli(["export", "xcf"]).startswith("Exported 1 GIMP files")
    job = json.loads((tmp_path / "last-job.json").read_text())
    shown = {(item["group"], item["name"]): item["visible"] for item in job["layers"]}
    assert shown[("Bollards", "Bollard 01")]
    assert not shown[("Collapsed Bollards", "Collapsed Bollard 01")]
    assert not shown[("Collapsed Bollard Shadows", "Collapsed Cast Shadow 01")]
    assert not shown[("Annotations", "Estimated Sizes")]

    assert [p.stem for p in (tmp_path / "output" / "gimp").iterdir()] == [photo.stem]
    with project_database() as database:
        assert database.connection.execute("SELECT COUNT(*) FROM exports").fetchone()[0] == 1
    run_cli(["photos", "map"])
    html = (tmp_path / "output" / "map" / "index.html").read_text(encoding="utf-8")
    assert f"../gimp/{photo.stem}.xcf" in html
    assert f"../previews/{photo.stem}.jpg" in html
    assert f"../previews/{photo.stem}-collapsed.jpg" in html


def test_unexpected_result_keeps_the_old_file(tmp_path: Path) -> None:
    destination = tmp_path / "gimp" / "a.xcf"
    destination.parent.mkdir()
    destination.write_text("old")
    original = Image.new("RGB", (60, 40))
    with pytest.raises(WalkingPathError, match="unexpected file"):
        export_xcf(original, sample_layers(), destination, fake_gimp(tmp_path, (1, 1)))
    failing = [sys.executable, "-c", "print('plug-in crashed')"]
    with pytest.raises(WalkingPathError, match="plug-in crashed"):
        export_xcf(original, sample_layers(), destination, failing)
    with pytest.raises(WalkingPathError, match="Could not run GIMP"):
        export_xcf(original, sample_layers(), destination, ["/no/such/gimp"])
    assert destination.read_text() == "old"
    assert list(destination.parent.iterdir()) == [destination]


def test_gimp_command(monkeypatch: pytest.MonkeyPatch) -> None:
    assert gimp_command("/opt/gimp") == ["/opt/gimp"]
    assert gimp_command(["podman", "run"]) == ["podman", "run"]
    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}" if "3.0" in name else None)
    assert gimp_command(None) == ["/bin/gimp-console-3.0"]
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(WalkingPathError, match="GIMP 3 was not found"):
        gimp_command(None)


def test_real_gimp(tmp_path: Path) -> None:
    """Set WALKPATH_TEST_GIMP to a command; {folder} becomes the folder it must reach."""
    configured = os.environ.get("WALKPATH_TEST_GIMP")
    if configured:
        command = shlex.split(configured.replace("{folder}", str(tmp_path)))
    else:
        try:
            command = gimp_command(None)
        except WalkingPathError:
            pytest.skip("GIMP 3 is not installed")
        if command[0].endswith("gimp-console"):
            pytest.skip("this may be GIMP 2")
    destination = tmp_path / "a.xcf"
    export_xcf(Image.new("RGB", (60, 40), "green"), sample_layers(), destination, command)
    assert destination.read_bytes().startswith(b"gimp xcf")


def test_script_is_installed() -> None:
    assert gimp_export.GIMP_SCRIPT.exists()
