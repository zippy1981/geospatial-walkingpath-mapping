"""Run Blender to render bollards as transparent layers (see ADR 0019)."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from walkingpath_mapping.bollards import Region
from walkingpath_mapping.errors import WalkingPathError

SCENE_SCRIPT = Path(__file__).with_name("blender_scene.py")
LAYERS = ("body", "contact_shadow", "cast_shadow")


@dataclass(frozen=True)
class RenderedBollard:
    """Transparent images of one bollard, and where they go in the photograph."""

    files: dict[str, Path]
    regions: dict[str, Region]


def blender_command(executable: str | None) -> list[str]:
    """Return how to run the scene script: with Blender itself, or its ``bpy`` package."""
    if executable:
        options = ["--background", "--factory-startup", "--python-exit-code", "1"]
        return [executable, *options, "--python", str(SCENE_SCRIPT), "--"]
    if importlib.util.find_spec("bpy") is None:
        raise WalkingPathError(
            "Rendering bollards needs Blender. Install it and set 'blender' in settings.toml to "
            "its path, or on Python 3.13 run: pip install -e '.[render]'"
        )
    return [sys.executable, str(SCENE_SCRIPT)]


def _script_version() -> str:
    return hashlib.sha256(SCENE_SCRIPT.read_bytes()).hexdigest()


def render_bollards(
    jobs: list[dict[str, Any]], cache: Path, executable: str | None = None
) -> list[RenderedBollard]:
    """Render each job, reusing images that were already rendered from the same job."""
    results = []
    missing = []
    for job in jobs:
        identity = json.dumps([_script_version(), job], sort_keys=True)
        folder = cache / hashlib.sha256(identity.encode()).hexdigest()[:20]
        files = {layer: folder / f"{layer}.png" for layer in LAYERS}
        regions = {
            layer: job["regions"]["body" if layer == "body" else "shadow"] for layer in LAYERS
        }
        results.append(RenderedBollard(files, regions))
        if not all(file.exists() for file in files.values()):
            missing.append((job, folder))
    if missing:
        command = blender_command(executable)
        cache.mkdir(parents=True, exist_ok=True)
        # Rendered elsewhere first, so an interrupted run leaves no partial images behind.
        with tempfile.TemporaryDirectory(dir=cache) as name:
            temporary = Path(name)
            tasks = [
                {
                    **job,
                    "outputs": {
                        layer: str((temporary / folder.name / f"{layer}.png").resolve())
                        for layer in LAYERS
                    },
                }
                for job, folder in missing
            ]
            job_file = temporary / "jobs.json"
            job_file.write_text(json.dumps(tasks), encoding="utf-8")
            _run([*command, str(job_file.resolve())])
            for _, folder in missing:
                if not folder.exists():
                    (temporary / folder.name).replace(folder)
    return results


def _run(command: list[str]) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise WalkingPathError(f"Could not start Blender: {exc}") from exc
    if result.returncode != 0:
        details = (result.stderr.strip() or result.stdout.strip()).splitlines()[-5:]
        raise WalkingPathError("Blender failed:\n" + "\n".join(details))
