"""Save a composition as a layered GIMP file (see ADR 0021)."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from walkingpath_mapping.composition import LABEL, Layer
from walkingpath_mapping.errors import WalkingPathError

GIMP_SCRIPT = Path(__file__).with_name("gimp_script.py")
# "gimp-console" may still be GIMP 2 on some systems, so the versioned names come first.
PROGRAMS = ("gimp-console-3.2", "gimp-console-3.0", "gimp-console-3", "gimp-console")


def gimp_command(setting: str | list[str] | None) -> list[str]:
    """Return how to start GIMP: the ``gimp`` setting, or the first one found."""
    if setting:
        return [setting] if isinstance(setting, str) else [str(part) for part in setting]
    for program in PROGRAMS:
        if found := shutil.which(program):
            return [found]
    raise WalkingPathError(
        "GIMP 3 was not found. Install it, or set 'gimp' in settings.toml to its gimp-console."
    )


def expected_tree(layers: list[Layer]) -> list[Any]:
    """Return the layer names the file should have, from top to bottom."""
    groups: dict[str, list[str]] = {}
    for layer in layers:
        groups.setdefault(layer.group, []).insert(0, layer.name)
    return [*([name, names] for name, names in reversed(groups.items())), "Original Photograph"]


def export_xcf(
    original: Image.Image, layers: list[Layer], destination: Path, command: list[str]
) -> None:
    """Write a GIMP file with the original at the bottom and the layers in groups above it.

    GIMP opens the finished file once more, and an existing file is only replaced if that
    shows every layer in its place.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Next to the destination, which a GIMP in a container needs to have access to anyway.
    with tempfile.TemporaryDirectory(dir=destination.parent) as name:
        folder = Path(name).resolve()
        # GIMP reads files, so every layer is handed over as one.
        original.save(
            folder / "original.png",
            icc_profile=original.info.get("icc_profile"),
            compress_level=1,
        )
        items = []
        for number, layer in enumerate(layers):
            path = folder / f"{number}.png"
            layer.image.save(path, compress_level=1)
            items.append(
                {
                    "group": layer.group,
                    "name": layer.name,
                    "path": str(path),
                    "offset": layer.offset,
                    "opacity": layer.opacity,
                    "visible": layer.visible,
                }
            )
        partial, report = folder / "result.xcf", folder / "report.json"
        job = {
            "original": str(folder / "original.png"),
            "layers": items,
            "comment": f"{LABEL}. Does not show existing conditions.",
            "output": str(partial),
            "report": str(report),
        }
        job_file = folder / "job.json"
        job_file.write_text(json.dumps(job), encoding="utf-8")
        script = folder / "script.py"
        shutil.copyfile(GIMP_SCRIPT, script)
        code = f"exec(open({str(script)!r}).read(), {{'JOB_FILE': {str(job_file)!r}}})"
        options = ["--no-interface", "--new-instance", "--no-data", "--no-fonts"]
        batch = ["--batch-interpreter", "python-fu-eval", "--batch", code, "--quit"]
        output = _run([*command, *options, *batch])
        # GIMP exits successfully even when a script fails, so check what it did.
        if not report.exists():
            raise WalkingPathError("GIMP did not create the file:\n" + "\n".join(output[-8:]))
        result = json.loads(report.read_text(encoding="utf-8"))
        if result["size"] != list(original.size) or result["layers"] != expected_tree(layers):
            raise WalkingPathError(f"GIMP created an unexpected file: {result}")
        partial.replace(destination)


def _run(command: list[str]) -> list[str]:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace", check=False, timeout=600
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WalkingPathError(f"Could not run GIMP: {exc}") from exc
    return (result.stdout + result.stderr).strip().splitlines()
