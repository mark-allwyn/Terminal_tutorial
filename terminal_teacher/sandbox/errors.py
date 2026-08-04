"""Named errors raised while materializing, copying, and tearing down sandboxes."""

from __future__ import annotations

from pathlib import Path


class SandboxError(Exception):
    """Base class for sandbox materialization and teardown failures."""


class SandboxEscapeError(SandboxError):
    """A recipe path resolved outside the sandbox root.

    Identifies both the sandbox root and the offending resolved path, so a
    malformed recipe or path fails at build time with a usable message
    instead of writing, copying, or deleting outside the sandbox root.
    """

    def __init__(self, root: Path, attempted: Path) -> None:
        self.root = root
        self.attempted = attempted
        super().__init__(f"path escapes sandbox root {root}: {attempted}")
