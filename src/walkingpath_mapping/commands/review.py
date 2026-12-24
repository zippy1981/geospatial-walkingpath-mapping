"""``walkpath review``: check and correct the pictures in a browser."""

import importlib.util
import subprocess
import sys
from pathlib import Path

from cyclopts import App

from walkingpath_mapping.errors import WalkingPathError

app = App(name="review", help="Check and correct the pictures in a browser.")


@app.default
def review(*, port: int = 8501, address: str = "localhost") -> None:
    """Open the review app. By default it only accepts connections from this computer.

    Parameters
    ----------
    port
        Port to listen on. The map links to 8501, unless ``review_url`` is set.
    address
        Address to listen on. Use ``0.0.0.0`` to accept connections from other
        computers; the app has no login, so only do that on a trusted network.
    """
    if importlib.util.find_spec("streamlit") is None:
        raise WalkingPathError("The review app needs Streamlit. Run: pip install -e '.[review]'")
    page = Path(__file__).parent.parent / "review_app.py"
    options = {
        "server.address": address,
        "server.port": str(port),
        "browser.gatherUsageStats": "false",
    }
    flags = [f"--{name}={value}" for name, value in options.items()]
    result = subprocess.run([sys.executable, "-m", "streamlit", "run", str(page), *flags])
    if result.returncode != 0:
        raise WalkingPathError("The review app stopped with an error.")
