"""Root ``walkpath`` command.

Every feature is a subcommand of this single entry point, in the style of
``git`` or ``terraform``. Subcommand groups live in
:mod:`walkingpath_mapping.commands` and are registered here by import path so
that they are only imported when invoked (see ADR 0003).
"""

import sys
from collections.abc import Sequence

from cyclopts import App

from walkingpath_mapping import __version__
from walkingpath_mapping.errors import WalkingPathError

app = App(
    name="walkpath",
    help="Map entrances to town-owned wooded land and render improvements to them.",
    version=__version__,
)

# Register subcommand groups lazily as "<module>:<attribute>". Because the module
# is not imported until the command runs, the help text is supplied here.
app.command(
    "walkingpath_mapping.commands.photos:app",
    name="photos",
    help="Fetch and index the photographs of the entrances.",
)
app.command(
    "walkingpath_mapping.commands.bollards:app",
    name="bollards",
    help="Add removable bollards to the photographs.",
)
app.command(
    "walkingpath_mapping.commands.export:app",
    name="export",
    help="Save finished pictures as GIMP files.",
)
app.command(
    "walkingpath_mapping.commands.markers:app",
    name="markers",
    help="Add reflective bands to wooden posts and rails without them.",
)
app.command(
    "walkingpath_mapping.commands.review:app",
    name="review",
    help="Check and correct the pictures in a browser.",
)
app.command(
    "walkingpath_mapping.commands.signs:app",
    name="signs",
    help="Remove regulatory signs from the photographs.",
)


def main(argv: Sequence[str] | None = None) -> None:
    """Console-script entry point.

    Parameters
    ----------
    argv
        Arguments excluding the program name; defaults to ``sys.argv[1:]``.
    """
    try:
        app(list(sys.argv[1:] if argv is None else argv))
    except WalkingPathError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except OSError as exc:
        # A missing or unreadable input file is the user's to fix, so no traceback.
        if exc.filename is None:
            raise
        print(f"Error: {exc.filename}: {exc.strerror}", file=sys.stderr)
        sys.exit(1)
