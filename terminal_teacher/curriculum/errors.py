"""Named errors raised while loading and validating curriculum content."""

from __future__ import annotations

from pathlib import Path


class CurriculumError(Exception):
    """A curriculum file failed to load or validate.

    Identifies the offending file and field so a broken lesson or recipe
    fails at load with a usable message, rather than surprising the author
    mid-session.
    """

    def __init__(self, path: Path, field: str, message: str) -> None:
        self.path = path
        self.field = field
        super().__init__(f"{path}: {field}: {message}")
