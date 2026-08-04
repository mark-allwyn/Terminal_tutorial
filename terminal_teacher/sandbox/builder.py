"""Materializes Recipes into disposable, deterministic Sandboxes.

A Sandbox is a fresh directory under one dedicated root inside the system
temp directory (`tempfile.gettempdir()`). Building the same Recipe with the
same build time produces trees identical by per-file content hash and by
mtime relative to that build time.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from terminal_teacher.curriculum.models import Recipe, RecipeFile
from terminal_teacher.sandbox.errors import SandboxEscapeError

#: Name of the single dedicated root all sandboxes live under, inside the
#: system temp directory. Kept separate from other temp files so a startup
#: sweep only ever touches directories this app created.
SANDBOX_ROOT_NAME = "terminal-teacher-sandboxes"

#: Orphan sandboxes older than this are removed by the startup sweep.
ORPHAN_MAX_AGE_SECONDS = 24 * 60 * 60


def sandbox_root() -> Path:
    """Return the single dedicated sandbox root, absolute and fully resolved.

    Derived from `tempfile.gettempdir()`, never from the `TMPDIR`
    environment variable directly: `gettempdir()` always returns a usable
    absolute path, while an unset or empty `TMPDIR` would otherwise yield a
    relative root. Every later containment and delete check depends on this
    being absolute and resolved, since `gettempdir()` itself may point
    through a symlink (e.g. `/tmp` on macOS).
    """
    return (Path(tempfile.gettempdir()) / SANDBOX_ROOT_NAME).resolve()


def _assert_contained(root: Path, target: Path) -> Path:
    """Resolve `target` and assert it is `root` itself or inside it.

    Called before every file and directory is created, copied, or deleted,
    so a path that escapes the sandbox root - whether from a malformed
    recipe or a symlink - raises `SandboxEscapeError` instead of touching
    anything outside the root.
    """
    resolved = target.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise SandboxEscapeError(root, resolved)
    return resolved


def _file_bytes(file: RecipeFile) -> bytes:
    """Compute a file's content: literal, seeded, or empty.

    Seeded content is generated deterministically from `seed` so two builds
    of the same recipe are byte-identical; no unseeded randomness is used.
    """
    if file.content is not None:
        return file.content.encode("utf-8")
    if file.seed is not None:
        size = file.size if file.size is not None else 0
        return _generate_seeded_bytes(file.seed, size)
    return b""


def _generate_seeded_bytes(seed: str, size: int) -> bytes:
    buf = bytearray()
    counter = 0
    while len(buf) < size:
        buf.extend(hashlib.sha256(f"{seed}:{counter}".encode()).digest())
        counter += 1
    return bytes(buf[:size])


def build_sandbox(recipe: Recipe, *, now: Callable[[], float] = time.time) -> Path:
    """Materialize `recipe` into a fresh directory under the sandbox root.

    File mtimes are set as `now() + mtime_offset`, so two builds using the
    same `now` are identical by content hash and by mtime relative to that
    build time.
    """
    root = sandbox_root()
    root.mkdir(parents=True, exist_ok=True)
    sandbox_dir = Path(tempfile.mkdtemp(prefix="sandbox-", dir=root))

    build_time = now()

    for directory in recipe.directories:
        target_dir = _assert_contained(root, sandbox_dir / directory.path)
        target_dir.mkdir(parents=True, exist_ok=True)

    for file in recipe.files:
        target = _assert_contained(root, sandbox_dir / file.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_file_bytes(file))
        mtime = build_time + file.mtime_offset
        os.utime(target, (mtime, mtime))

    return sandbox_dir


def copy_sandbox(path: Path) -> Path:
    """Duplicate a sandbox into an independent Pristine copy for Replay grading.

    The copy is a separate directory under the same sandbox root; later
    mutating or tearing down one has no effect on the other. Symlinks are
    copied as symlinks rather than followed, so a copy never reaches
    outside the sandbox it duplicates.
    """
    root = sandbox_root()
    source = _assert_contained(root, Path(path))
    destination = Path(tempfile.mkdtemp(prefix="pristine-", dir=root))
    shutil.copytree(source, destination, symlinks=True, dirs_exist_ok=True)
    return destination


def teardown_sandbox(path: Path) -> None:
    """Remove a sandbox tree without following any symlink out of the root.

    A no-op if the tree has already been removed, so this is safe to call
    from a `finally` block regardless of what happened during use. `path`
    is still resolved and asserted inside the sandbox root before removal.
    """
    root = sandbox_root()
    assert root.is_absolute() and root == root.resolve(), (
        f"sandbox root must be absolute and resolved before cleanup: {root}"
    )
    target = _assert_contained(root, Path(path))
    if target.is_symlink():
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)


def sweep_orphan_sandboxes(
    *,
    max_age: float = ORPHAN_MAX_AGE_SECONDS,
    now: Callable[[], float] = time.time,
) -> None:
    """Remove sandboxes under the root older than `max_age` seconds.

    A no-op if the root does not exist: the root is only ever created by
    `build_sandbox`, so a startup sweep never creates the very root it is
    meant to clean.
    """
    root = sandbox_root()
    assert root.is_absolute() and root == root.resolve(), (
        f"sandbox root must be absolute and resolved before cleanup: {root}"
    )
    if not root.exists():
        return

    cutoff = now() - max_age
    for entry in root.iterdir():
        if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
            continue
        if entry.is_symlink():
            entry.unlink()
        else:
            shutil.rmtree(entry)
