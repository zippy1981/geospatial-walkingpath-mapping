"""Exceptions shared by the subcommands."""


class WalkingPathError(Exception):
    """An expected failure, reported to the user as a one-line message rather than a traceback."""
