"""``walkpath signs``: remove regulatory signs from the photographs."""

from functools import cache

from cyclopts import App

from walkingpath_mapping.config import get_settings
from walkingpath_mapping.detection import LocalSignModels
from walkingpath_mapping.errors import WalkingPathError
from walkingpath_mapping.inpainting import lama_fill, telea_fill
from walkingpath_mapping.project import project_database, work_dir
from walkingpath_mapping.signs import Inpainter, process_photo

app = App(name="signs", help="Remove regulatory signs from the photographs.")


@app.command
def process(
    photo: str | None = None, *, inpainter: Inpainter = "lama", redetect: bool = False
) -> str:
    """Find the signs, mask them and reconstruct the background behind them.

    Finished work is skipped, so an interrupted run can simply be started again. The
    originals are never modified, and hand-corrected masks are kept.

    Parameters
    ----------
    photo
        File name or id of one photograph. Defaults to all of them.
    inpainter
        How to reconstruct the background: the LaMa model, or OpenCV's rough but
        model-free Telea method.
    redetect
        Find the signs again, replacing hand-corrected masks.
    """
    device = get_settings().get("device", "cpu")
    # Loaded once, and only if a photograph needs them.
    models = cache(lambda: LocalSignModels(device))
    fill = cache(lama_fill if inpainter == "lama" else lambda: telea_fill)
    processed = skipped = 0
    failures = []
    with project_database() as database:
        photographs = [database.photograph(photo)] if photo else database.photographs()
        if not photographs:
            raise WalkingPathError("No photographs. Run 'walkpath photos index' first.")
        for item in photographs:
            try:
                done = process_photo(
                    database,
                    item,
                    work_dir(),
                    models=models,
                    fill=fill,
                    inpainter=inpainter,
                    redetect=redetect,
                )
            except (WalkingPathError, OSError, RuntimeError) as exc:
                failures.append(f"{item.filename}: {exc}")
                continue
            processed += done
            skipped += not done
    if failures:
        raise WalkingPathError("Some photographs failed.\n" + "\n".join(failures))
    return f"Processed {processed} photographs; {skipped} were already up to date."
