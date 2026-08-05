"""Tests for the session: pure helpers here, the full loop end-to-end below.

The helper tests need no terminal. The end-to-end test (added last) drives a
whole session under a real PTY and asserts the recorded attempt, synchronising
on process exit and hook reports, never on terminal output.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from terminal_teacher.__main__ import main
from terminal_teacher.curriculum.models import Lesson
from terminal_teacher.session import partition_lessons, relative_cwd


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
