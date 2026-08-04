"""Named errors raised while materializing, copying, and tearing down sandboxes."""

from __future__ import annotations

from pathlib import Path


class SandboxError(Exception):
    """Base class for sandbox materialization and teardown failures."""


class SandboxEscapeError(SandboxError):
    """A recipe path resolved outside the sandbox root.

    Identifies the sandbox root, the path as originally declared (before
    resolution), and the resolved path it produced, so a malformed recipe
    or path fails with a usable message instead of writing, copying, or
    deleting outside the sandbox root. `declared` matters because
    `resolve()` collapses navigation like `../../escape.txt` into an
    absolute path, which on its own no longer shows what the recipe wrote.
    """

    def __init__(self, root: Path, resolved: Path, declared: str) -> None:
        self.root = root
        self.resolved = resolved
        self.declared = declared
        super().__init__(
            f"path escapes sandbox root {root}: declared {declared!r} resolved to {resolved}"
        )


class SandboxRootError(SandboxError):
    """The computed sandbox root is not absolute and fully resolved.

    Raised instead of using `assert`: `assert` statements are stripped
    when Python runs with `-O` or `PYTHONOPTIMIZE` set, which would
    silently remove the guard that sits in front of every `shutil.rmtree`
    call. This error cannot be compiled away.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        super().__init__(f"sandbox root is not absolute and fully resolved: {root}")
