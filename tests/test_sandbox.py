"""Tests for sandbox materialization, copying, and teardown.

Every assertion goes through the public sandbox functions (`build_sandbox`,
`copy_sandbox`, `teardown_sandbox`, `sweep_orphan_sandboxes`), never against
internals, so the implementation can be restructured without rewriting
these tests.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from terminal_teacher.curriculum.models import Recipe, RecipeDirectory, RecipeFile
from terminal_teacher.sandbox import (
    SandboxEscapeError,
    SandboxRootError,
    build_sandbox,
    copy_sandbox,
    sandbox_root,
    sweep_orphan_sandboxes,
    teardown_sandbox,
)
from terminal_teacher.sandbox import builder as builder_module


def test_build_sandbox_returns_fresh_directory_under_dedicated_root() -> None:
    recipe = Recipe(name="empty-tree", directories=(RecipeDirectory(path="work"),))

    sandbox_path = build_sandbox(recipe)

    tempdir_root = Path(tempfile.gettempdir()).resolve()
    assert sandbox_path.is_dir()
    assert sandbox_path.is_relative_to(tempdir_root)
    assert sandbox_path != tempdir_root


def _content_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_build_sandbox_is_deterministic_by_content_hash_and_relative_mtime() -> None:
    recipe = Recipe(
        name="seeded-tree",
        directories=(RecipeDirectory(path="logs"),),
        files=(RecipeFile(path="logs/app.log", seed="app-log", size=256, mtime_offset=-86400),),
    )
    build_time_a = 1_700_000_000.0
    build_time_b = 1_800_000_000.0

    sandbox_a = build_sandbox(recipe, now=lambda: build_time_a)
    sandbox_b = build_sandbox(recipe, now=lambda: build_time_b)

    file_a = sandbox_a / "logs" / "app.log"
    file_b = sandbox_b / "logs" / "app.log"
    assert _content_hash(file_a) == _content_hash(file_b)

    offset_a = file_a.stat().st_mtime - build_time_a
    offset_b = file_b.stat().st_mtime - build_time_b
    assert offset_a == offset_b == recipe.files[0].mtime_offset


def test_build_sandbox_rejects_file_path_that_escapes_the_root() -> None:
    recipe = Recipe(
        name="escaping-tree",
        files=(RecipeFile(path="../../escape.txt", content="gotcha"),),
    )

    with pytest.raises(SandboxEscapeError) as excinfo:
        build_sandbox(recipe)

    assert "../../escape.txt" in excinfo.value.declared


def test_build_sandbox_rejects_directory_path_that_escapes_the_root() -> None:
    recipe = Recipe(
        name="escaping-tree",
        directories=(RecipeDirectory(path="../../escape-dir"),),
    )

    with pytest.raises(SandboxEscapeError) as excinfo:
        build_sandbox(recipe)

    assert "../../escape-dir" in excinfo.value.declared


def test_assert_contained_for_write_rejects_symlink_leaf_pointing_outside_root(
    tmp_path: Path,
) -> None:
    """Exercises the private `_assert_contained_for_write` helper directly.

    No public caller can reach this today: `build_sandbox` always starts
    from a fresh `mkdtemp`, and a `Recipe` has no way to declare a
    symlink, so a write can never actually land on a pre-existing symlink
    leaf through the public API. This is defence-in-depth for a path
    nothing currently reaches, which is why the helper is tested directly
    instead of through `build_sandbox`.
    """
    victim = tmp_path / "victim.txt"
    victim.write_text("original")

    root = sandbox_root()
    sandbox_dir = Path(tempfile.mkdtemp(prefix="sandbox-", dir=root))
    planted = sandbox_dir / "planted"
    planted.symlink_to(victim)

    with pytest.raises(SandboxEscapeError):
        builder_module._assert_contained_for_write(root, planted)

    assert victim.read_text() == "original"

    teardown_sandbox(sandbox_dir)


def test_copy_sandbox_produces_independent_pristine_duplicate() -> None:
    recipe = Recipe(
        name="one-file",
        files=(RecipeFile(path="notes.txt", content="original"),),
    )
    original = build_sandbox(recipe)

    pristine = copy_sandbox(original)

    assert pristine != original
    assert (pristine / "notes.txt").read_text() == "original"

    (original / "notes.txt").write_text("mutated")
    (original / "extra.txt").write_text("new file")

    assert (pristine / "notes.txt").read_text() == "original"
    assert not (pristine / "extra.txt").exists()


def test_copy_sandbox_preserves_a_symlink_as_a_link_rather_than_following_it(
    tmp_path: Path,
) -> None:
    external = tmp_path / "external"
    external.mkdir()
    (external / "keep.txt").write_text("original target")

    recipe = Recipe(name="empty-tree")
    original = build_sandbox(recipe)
    (original / "link-to-external").symlink_to(external, target_is_directory=True)

    pristine = copy_sandbox(original)

    copied_link = pristine / "link-to-external"
    assert copied_link.is_symlink()
    assert os.readlink(copied_link) == str(external)

    teardown_sandbox(original)
    teardown_sandbox(pristine)


def test_copy_sandbox_rejects_symlink_source_pointing_outside_root(tmp_path: Path) -> None:
    external = tmp_path / "external"
    external.mkdir()
    (external / "secret.txt").write_text("outside content")

    root = sandbox_root()
    root.mkdir(parents=True, exist_ok=True)
    escaping_source = root / "escaping-source-link"
    if escaping_source.is_symlink():
        escaping_source.unlink()
    escaping_source.symlink_to(external, target_is_directory=True)

    pristines_before = {p.name for p in root.glob("pristine-*")}

    with pytest.raises(SandboxEscapeError):
        copy_sandbox(escaping_source)

    new_pristines = {p.name for p in root.glob("pristine-*")} - pristines_before
    assert new_pristines == set()

    escaping_source.unlink()


def test_teardown_sandbox_removes_tree_even_when_caller_raises() -> None:
    recipe = Recipe(name="one-file", files=(RecipeFile(path="notes.txt", content="hi"),))
    path = build_sandbox(recipe)

    class DeliberateFailure(Exception):
        pass

    with pytest.raises(DeliberateFailure):
        try:
            raise DeliberateFailure("caller broke mid-exercise")
        finally:
            teardown_sandbox(path)

    assert not path.exists()


def test_teardown_sandbox_does_not_follow_symlink_pointing_outside_root(
    tmp_path: Path,
) -> None:
    external = tmp_path / "external"
    external.mkdir()
    marker = external / "keep.txt"
    marker.write_text("do not delete me")

    recipe = Recipe(name="empty-tree")
    path = build_sandbox(recipe)
    (path / "escape-link").symlink_to(external, target_is_directory=True)

    teardown_sandbox(path)

    assert not path.exists()
    assert marker.exists()
    assert marker.read_text() == "do not delete me"


def test_teardown_sandbox_refuses_a_path_outside_the_sandbox_root(tmp_path: Path) -> None:
    external = tmp_path / "external"
    external.mkdir()
    marker = external / "keep.txt"
    marker.write_text("do not delete me")

    with pytest.raises(SandboxEscapeError):
        teardown_sandbox(external)

    assert external.exists()
    assert marker.exists()
    assert marker.read_text() == "do not delete me"


def test_sweep_orphan_sandboxes_is_noop_when_root_does_not_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "unused-tmp"))
    root = sandbox_root()
    assert not root.exists()

    sweep_orphan_sandboxes()

    assert not root.exists()


def test_sweep_orphan_sandboxes_removes_only_directories_older_than_max_age() -> None:
    recipe = Recipe(name="empty-tree")
    stale = build_sandbox(recipe)
    fresh = build_sandbox(recipe)

    day = 24 * 60 * 60
    stale_mtime = 1_000_000.0 - 10
    os.utime(stale, (stale_mtime, stale_mtime))
    fresh_mtime = 1_000_000.0 + day - 10
    os.utime(fresh, (fresh_mtime, fresh_mtime))

    sweep_orphan_sandboxes(now=lambda: 1_000_000.0 + day)

    assert not stale.exists()
    assert fresh.exists()

    teardown_sandbox(fresh)


def _assert_root_and_deletes_stay_absolute(
    monkeypatch: pytest.MonkeyPatch, tmpdir_value: str | None
) -> None:
    """Shared body for the two required TMPDIR negative tests.

    Forces `tempfile.gettempdir` to recompute under the given `TMPDIR`
    state, then proves the computed root is absolute and that every path
    `teardown_sandbox` hands to `shutil.rmtree` is absolute too.
    """
    monkeypatch.setattr(tempfile, "tempdir", None)
    if tmpdir_value is None:
        monkeypatch.delenv("TMPDIR", raising=False)
    else:
        monkeypatch.setenv("TMPDIR", tmpdir_value)

    root = sandbox_root()
    assert root.is_absolute()
    assert root == root.resolve()

    recipe = Recipe(name="empty-tree")
    sandbox_path = build_sandbox(recipe)
    assert sandbox_path.is_absolute()

    rmtree_calls: list[Path] = []
    real_rmtree = shutil.rmtree

    def spy_rmtree(path: Path) -> None:
        rmtree_calls.append(path)
        real_rmtree(path)

    monkeypatch.setattr(shutil, "rmtree", spy_rmtree)
    teardown_sandbox(sandbox_path)

    assert rmtree_calls
    assert all(call.is_absolute() for call in rmtree_calls)


def test_sandbox_root_and_teardown_use_only_absolute_paths_with_tmpdir_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_root_and_deletes_stay_absolute(monkeypatch, None)


def test_sandbox_root_and_teardown_use_only_absolute_paths_with_tmpdir_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _assert_root_and_deletes_stay_absolute(monkeypatch, "")


def test_teardown_sandbox_raises_named_error_when_root_is_not_resolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(builder_module, "sandbox_root", lambda: Path("relative-root"))

    with pytest.raises(SandboxRootError):
        teardown_sandbox(Path("relative-root/some-sandbox"))


def test_sweep_orphan_sandboxes_raises_named_error_when_root_is_not_resolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(builder_module, "sandbox_root", lambda: Path("relative-root"))

    with pytest.raises(SandboxRootError):
        sweep_orphan_sandboxes()


def test_sweep_orphan_sandboxes_does_not_follow_symlink_pointing_outside_root(
    tmp_path: Path,
) -> None:
    external = tmp_path / "external"
    external.mkdir()
    marker = external / "keep.txt"
    marker.write_text("do not delete me")

    recipe = Recipe(name="empty-tree")
    orphan = build_sandbox(recipe)
    (orphan / "escape-link").symlink_to(external, target_is_directory=True)

    day = 24 * 60 * 60
    stale_mtime = 1_000_000.0 - 10
    os.utime(orphan, (stale_mtime, stale_mtime))

    sweep_orphan_sandboxes(now=lambda: 1_000_000.0 + day)

    assert not orphan.exists()
    assert marker.exists()
    assert marker.read_text() == "do not delete me"


def test_sweep_orphan_sandboxes_removes_stale_symlink_direct_child_of_root(
    tmp_path: Path,
) -> None:
    """A symlink can itself be a direct child of the root (e.g. a leftover
    from an older version, or a hand-placed one), not just an entry inside
    a sandbox directory. The sweep must judge it by its own mtime and
    remove it as a link, never by resolving through it.
    """
    external = tmp_path / "external"
    external.mkdir()
    marker = external / "keep.txt"
    marker.write_text("do not delete me")

    root = sandbox_root()
    root.mkdir(parents=True, exist_ok=True)
    orphan_link = root / "orphan-link"
    if orphan_link.is_symlink():
        orphan_link.unlink()
    orphan_link.symlink_to(external, target_is_directory=True)

    day = 24 * 60 * 60
    stale_mtime = 1_000_000.0 - 10
    os.utime(orphan_link, (stale_mtime, stale_mtime), follow_symlinks=False)

    sweep_orphan_sandboxes(now=lambda: 1_000_000.0 + day)

    assert not orphan_link.is_symlink()
    assert not orphan_link.exists()
    assert marker.exists()
    assert marker.read_text() == "do not delete me"


def test_sandbox_lifecycle_never_changes_the_process_working_directory() -> None:
    starting_cwd = os.getcwd()
    recipe = Recipe(
        name="one-file",
        directories=(RecipeDirectory(path="work"),),
        files=(RecipeFile(path="work/notes.txt", content="hi"),),
    )

    sandbox_path = build_sandbox(recipe)
    assert os.getcwd() == starting_cwd

    pristine = copy_sandbox(sandbox_path)
    assert os.getcwd() == starting_cwd

    sweep_orphan_sandboxes()
    assert os.getcwd() == starting_cwd

    teardown_sandbox(pristine)
    teardown_sandbox(sandbox_path)
    assert os.getcwd() == starting_cwd
