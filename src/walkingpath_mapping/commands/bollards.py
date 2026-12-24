"""``walkpath bollards``: add removable bollards to the photographs."""

import shutil
from pathlib import Path

from cyclopts import App

from walkingpath_mapping.blender import render_bollards
from walkingpath_mapping.bollards import Light, configured_model, render_job
from walkingpath_mapping.camera import EYE_HEIGHT, Camera
from walkingpath_mapping.config import get_settings
from walkingpath_mapping.project import output_dir, work_dir

app = App(name="bollards", help="Add removable bollards to the photographs.")

PREVIEW_CAMERA = Camera(900, 1200, 1500, EYE_HEIGHT, 0.3)
PREVIEW_FOOT = (450.0, 1050.0)


def render_cache() -> Path:
    """Directory of rendered bollards, which can always be rendered again."""
    return work_dir() / "renders"


@app.command
def preview() -> str:
    """Render the bollard by itself, to check the model and the Blender installation."""
    settings = get_settings()
    model = configured_model(settings.get("bollard"))
    job = render_job(model, PREVIEW_CAMERA, Light(), PREVIEW_FOOT)
    rendered = render_bollards([job], render_cache(), settings.get("blender"))[0]
    destination = output_dir() / "previews" / "bollard.png"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(rendered.files["body"], destination)
    return f"Rendered a {model.name} to {destination}"
