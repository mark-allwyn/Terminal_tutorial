"""Tests for the rendered pages: concept, hint, verdict, and startup notices."""

from __future__ import annotations

from terminal_teacher.curriculum.models import Lesson
from terminal_teacher.ui.pages import (
    render_concept,
    render_excluded_lessons,
    render_hint,
    render_verdict,
)


def _lesson() -> Lesson:
    return Lesson(
        id="finding-things",
        module="finding-things",
        title="Finding things",
        requires=("find",),
        concept="Use find to walk the tree and filter by name.",
        exercises=(),
    )


def test_concept_shows_title_and_prose() -> None:
    out = render_concept(_lesson())
    assert "Finding things" in out
    assert "Use find to walk the tree and filter by name." in out


def test_hint_shows_the_indexed_hint_and_its_position() -> None:
    out = render_hint(("first hint", "second hint"), 0)
    assert "first hint" in out
    assert "1" in out and "2" in out


def test_hint_past_the_end_says_no_more() -> None:
    assert "no more hints" in render_hint(("a", "b"), 2).lower()


def test_verdict_shows_the_command_and_the_idiomatic_solution() -> None:
    out = render_verdict(
        outcome="pass",
        learner_command="fd -e md . reports",
        idiomatic="find reports -name '*.md'",
    )
    assert "fd -e md . reports" in out
    assert "find reports -name '*.md'" in out
    assert "idiomatic" in out.lower()


def test_verdict_without_a_command_still_renders() -> None:
    out = render_verdict(outcome="abandoned", learner_command="", idiomatic="find . -type f")
    assert "find . -type f" in out


def test_excluded_lessons_names_each_lesson_and_its_missing_binaries() -> None:
    out = render_excluded_lessons([("finding-things", ["fd", "rg"])])
    assert "finding-things" in out
    assert "fd" in out and "rg" in out


def test_no_excluded_lessons_renders_empty() -> None:
    assert render_excluded_lessons([]) == ""
