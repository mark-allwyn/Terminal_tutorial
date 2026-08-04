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
from terminal_teacher.sandbox.errors import SandboxEscapeError, SandboxRootError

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


def _require_resolved_root(root: Path) -> None:
    """Raise `SandboxRootError` unless `root` is absolute and fully resolved.

    Guards every cleanup entry point, in front of every `shutil.rmtree`
    call. Deliberately a `raise` rather than an `assert`: `assert`
    statements are stripped when Python runs with `-O` or
    `PYTHONOPTIMIZE` set, which would silently disable this guard.
    """
    if not (root.is_absolute() and root == root.resolve()):
        raise SandboxRootError(root)


def _assert_contained_for_write(root: Path, target: Path) -> Path:
    """Fully resolve `target`, symlinks included, and assert it is inside `root`.

    Used wherever a path is about to be written to or read from: creating a
    directory, writing a file, or copying a tree as the *source*. These
    operations follow a symlink at the leaf (`open()`, `shutil.copytree`
    reading through it, and so on), so containment has to be judged by
    where the symlink actually points, not by where the link itself sits.
    A path that escapes the sandbox root - whether from a malformed recipe
    or a symlink - raises `SandboxEscapeError` instead of writing to or
    reading from anything outside the root.
    """
    resolved = target.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise SandboxEscapeError(root, resolved, str(target))
    return resolved


def _assert_contained_for_removal(root: Path, target: Path) -> Path:
    """Resolve `target` for containment and assert it is inside `root`.

    Used wherever a path is about to be removed: `teardown_sandbox` and,
    through it, `sweep_orphan_sandboxes`. A symlink's own location is what
    gets checked here, not where it points: a link placed inside the root
    may legitimately target somewhere else, and it is still ours to
    remove, so removal must not be blocked by - or follow - wherever the
    link happens to point. For a symlink, only the parent chain is
    resolved, so an ancestor symlink (e.g. `/tmp` -> `/private/tmp` on
    macOS) still collapses correctly while the leaf's own link-ness is
    preserved for the caller to act on.
    """
    resolved = target.parent.resolve() / target.name if target.is_symlink() else target.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise SandboxEscapeError(root, resolved, str(target))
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
        target_dir = _assert_contained_for_write(root, sandbox_dir / directory.path)
        target_dir.mkdir(parents=True, exist_ok=True)

    for file in recipe.files:
        target = _assert_contained_for_write(root, sandbox_dir / file.path)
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
    source = _assert_contained_for_write(root, Path(path))
    destination = Path(tempfile.mkdtemp(prefix="pristine-", dir=root))
    shutil.copytree(source, destination, symlinks=True, dirs_exist_ok=True)
    return destination


def teardown_sandbox(path: Path) -> None:
    """Remove a sandbox tree without following any symlink out of the root.

    A no-op if the tree has already been removed, so this is safe to call
    from a `finally` block regardless of what happened during use. `path`
    is still resolved and asserted inside the sandbox root before removal.

    Whether `path` itself is a symlink is decided from the raw, unresolved
    argument, not from the result of `_assert_contained_for_removal`:
    fully resolving a symlink dereferences it, so checking `is_symlink()`
    on a fully-resolved result can never be true, and that branch would
    never run.
    """
    root = sandbox_root()
    _require_resolved_root(root)
    raw = Path(path)
    is_link = raw.is_symlink()
    target = _assert_contained_for_removal(root, raw)
    if is_link:
        raw.unlink()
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
    meant to clean. Age is read with `follow_symlinks=False`, so a stale
    symlink left directly under the root is judged by its own mtime, not
    by whatever it happens to point at. Removal is delegated to
    `teardown_sandbox`, so the root has exactly one symlink-safe removal
    path instead of two that could drift apart.
    """
    root = sandbox_root()
    _require_resolved_root(root)
    if not root.exists():
        return

    cutoff = now() - max_age
    for entry in root.iterdir():
        if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
            continue
        teardown_sandbox(entry)
