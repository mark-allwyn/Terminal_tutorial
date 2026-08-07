"""Tests for the session: pure helpers here, the full loop end-to-end below.

The helper tests need no terminal. The end-to-end test (added last) drives a
whole session under a real PTY and asserts the recorded attempt, synchronising
on process exit and hook reports, never on terminal output.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import select
import shutil
import struct
import termios
import time
from pathlib import Path

import pytest

from terminal_teacher.__main__ import main
from terminal_teacher.curriculum.models import Curriculum, Exercise, Lesson, Recipe, RecipeFile
from terminal_teacher.progress import AttemptRecord, ProgressStore
from terminal_teacher.session import partition_lessons, relative_cwd, run_session
from terminal_teacher.verify import OutputMatchVerifier


def _lesson(lesson_id: str, requires: tuple[str, ...]) -> Lesson:
    return Lesson(
        id=lesson_id,
        module="m",
        title="t",
        requires=requires,
        concept="c",
        exercises=(),
    )


def test_relative_cwd_maps_a_subdirectory(tmp_path: Path) -> None:
    assert relative_cwd(str(tmp_path / "reports"), tmp_path) == "reports"


def test_relative_cwd_of_the_root_is_dot(tmp_path: Path) -> None:
    assert relative_cwd(str(tmp_path), tmp_path) == "."


def test_relative_cwd_outside_the_sandbox_falls_back_to_dot(tmp_path: Path) -> None:
    assert relative_cwd("/etc", tmp_path) == "."


def test_partition_keeps_lessons_whose_binaries_are_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda binary, path=None: "/usr/bin/" + binary)
    kept, excluded = partition_lessons([_lesson("a", ("find", "rg"))])
    assert [lesson.id for lesson in kept] == ["a"]
    assert excluded == []


def test_partition_excludes_lessons_missing_a_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda binary, path=None: None if binary == "fd" else "/x")
    kept, excluded = partition_lessons([_lesson("a", ("find", "fd"))])
    assert kept == []
    assert excluded == [("a", ["fd"])]


def test_repair_flag_restores_the_terminal_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        "terminal_teacher.__main__.restore_terminal_escapes",
        lambda *args, **kwargs: calls.append(True),
    )
    exit_code = main(["--repair"])
    assert exit_code == 0
    assert calls == [True]


def _one_exercise_curriculum() -> Curriculum:
    recipe = Recipe(
        name="e2e",
        files=(RecipeFile(path="a.txt", content="a\n"), RecipeFile(path="b.txt", content="b\n")),
    )
    exercise = Exercise(
        id="e2e.find",
        type="output_match",
        task="List every file under the current directory.",
        recipe=recipe,
        solution="find . -type f",
        normalize=("sort_lines",),
        hints=("find walks the tree; -type f keeps plain files.",),
        should_fail=(),
    )
    lesson = Lesson(
        id="e2e",
        module="e2e",
        title="End to end",
        requires=("find",),
        concept="Use find to list files.",
        exercises=(exercise,),
    )
    return Curriculum(lessons=(lesson,), recipes={"e2e": recipe})


def _two_exercise_curriculum() -> Curriculum:
    recipe = Recipe(name="e2e", files=(RecipeFile(path="a.txt", content="a\n"),))
    exercises = tuple(
        Exercise(
            id=f"e2e.find{n}",
            type="output_match",
            task=f"List the files (round {n}).",
            recipe=recipe,
            solution="find . -type f",
            normalize=("sort_lines",),
            hints=("use find",),
            should_fail=(),
        )
        for n in (1, 2)
    )
    lesson = Lesson(
        id="e2e",
        module="e2e",
        title="End to end",
        requires=("find",),
        concept="Use find to list files.",
        exercises=exercises,
    )
    return Curriculum(lessons=(lesson,), recipes={"e2e": recipe})


def _read_rows(db_path: Path) -> list[AttemptRecord]:
    if not db_path.exists():
        return []
    try:
        store = ProgressStore.open(db_path)
    except Exception:
        return []
    try:
        return store.all_attempts()
    finally:
        store.close()


def _drain_until(master_fd: int, child: int, predicate: object, *, timeout: float) -> bool:
    """Drain the master until `predicate()` is true or the child exits."""
    assert callable(predicate)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        done, _ = os.waitpid(child, os.WNOHANG)
        if done == child:
            return bool(predicate())
        ready, _, _ = select.select([master_fd], [], [], 0.05)
        if ready:
            with contextlib.suppress(OSError):
                os.read(master_fd, 65536)
    return bool(predicate())


def _drain_until_exit(child: int, master_fd: int, *, timeout: float) -> int:
    """Drain the master and wait for the child to exit, never blocking it.

    The child forwards its shell's output to the slave; if the master is not
    read, the pty buffer fills and the child blocks on write. So this keeps
    reading while polling for exit. Synchronisation is on process exit, never
    on the content read.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        done, status = os.waitpid(child, os.WNOHANG)
        if done == child:
            return status
        ready, _, _ = select.select([master_fd], [], [], 0.1)
        if ready:
            with contextlib.suppress(OSError):
                os.read(master_fd, 65536)
    os.kill(child, 9)
    os.waitpid(child, 0)
    raise AssertionError("session did not exit within the timeout")


def test_full_session_under_a_pty_records_the_attempt(tmp_path: Path) -> None:
    if not hasattr(os, "login_tty"):  # pragma: no cover - platform guard
        pytest.skip("os.login_tty is required for the end-to-end PTY test")

    rows = _drive_session(tmp_path, b" find . -type f\n")

    assert len(rows) == 1
    row = rows[0]
    assert row.exercise_id == "e2e.find"
    assert row.outcome == "pass"
    assert row.first_attempt is True
    assert row.hint_count == 0
    assert row.elapsed >= 0


def test_ending_the_shell_is_recorded_as_abandonment(tmp_path: Path) -> None:
    if not hasattr(os, "login_tty"):  # pragma: no cover - platform guard
        pytest.skip("os.login_tty is required for the end-to-end PTY test")

    # Advance past the concept, then leave the shell without solving.
    rows = _drive_session(tmp_path, b" exit\n")

    assert len(rows) == 1
    assert rows[0].outcome == "abandoned"
    assert rows[0].first_attempt is False


def _spawn_session(tmp_path: Path, curriculum: Curriculum) -> tuple[int, int, Path]:
    """Fork a child running the session on a fresh PTY; return (child, master, db)."""
    real_zshrc = tmp_path / "zshrc"
    real_zshrc.write_text("")  # empty, so the run is hermetic
    db_path = tmp_path / "progress.db"

    master_fd, slave_fd = os.openpty()
    fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))

    child = os.fork()
    if child == 0:  # pragma: no cover - runs in the forked child
        os.close(master_fd)
        os.login_tty(slave_fd)
        try:
            store = ProgressStore.open(db_path)
            run_session(
                curriculum=curriculum,
                store=store,
                stdin_fd=0,
                stdout_fd=1,
                real_zshrc=real_zshrc,
                verifier=OutputMatchVerifier(),
            )
            store.close()
        except BaseException:
            os._exit(1)
        os._exit(0)

    os.close(slave_fd)
    return child, master_fd, db_path


def _drive_session(tmp_path: Path, keystrokes: bytes) -> list[AttemptRecord]:
    """Run one full session under a PTY, feeding `keystrokes`, return the rows."""
    child, master_fd, db_path = _spawn_session(tmp_path, _one_exercise_curriculum())
    try:
        os.write(master_fd, keystrokes)
        status = _drain_until_exit(child, master_fd, timeout=30.0)
    finally:
        os.close(master_fd)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
    return _read_rows(db_path)


def test_a_session_pauses_between_exercises_until_a_key_is_pressed(tmp_path: Path) -> None:
    if not hasattr(os, "login_tty"):  # pragma: no cover - platform guard
        pytest.skip("os.login_tty is required for the end-to-end PTY test")

    child, master_fd, db_path = _spawn_session(tmp_path, _two_exercise_curriculum())
    try:
        # Advance the concept and solve the first exercise.
        os.write(master_fd, b" find . -type f\n")
        assert _drain_until(
            master_fd, child, lambda: len(_read_rows(db_path)) >= 1, timeout=30.0
        ), "first exercise was never recorded"

        # The first verdict is up and the session is waiting; it must not have
        # advanced to the second exercise on its own.
        assert os.waitpid(child, os.WNOHANG)[0] == 0, "session did not pause after the verdict"

        # A keypress releases it; then solve the second exercise.
        os.write(master_fd, b" find . -type f\n")
        status = _drain_until_exit(child, master_fd, timeout=30.0)
    finally:
        os.close(master_fd)

    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
    rows = _read_rows(db_path)
    # Exercise order is shuffled per session, so assert the set, not the order.
    assert sorted(r.exercise_id for r in rows) == ["e2e.find1", "e2e.find2"]
    assert all(r.outcome == "pass" for r in rows)


def test_typing_quit_leaves_the_tutorial_early(tmp_path: Path) -> None:
    if not hasattr(os, "login_tty"):  # pragma: no cover - platform guard
        pytest.skip("os.login_tty is required for the end-to-end PTY test")

    # Two exercises available, but quit on the first ends the whole session.
    child, master_fd, db_path = _spawn_session(tmp_path, _two_exercise_curriculum())
    try:
        os.write(master_fd, b" quit\n")
        status = _drain_until_exit(child, master_fd, timeout=30.0)
    finally:
        os.close(master_fd)

    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
    rows = _read_rows(db_path)
    assert len(rows) == 1  # the second exercise never ran
    assert rows[0].outcome == "abandoned"
