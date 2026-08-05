"""The curriculum self-test: every shipped exercise grades itself honestly.

This is the highest-value test point in the project. Grading content through
the same verifier a session uses means a broken exercise - a reference
solution that no longer produces what its task describes, a recipe missing the
files the task talks about, or normalization that has drifted so permissive a
wrong answer slips through - fails here, in CI, rather than surprising a
learner mid-session.

Every assertion runs the real tools live, exactly as a session would.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from terminal_teacher.curriculum.loader import load_curriculum
from terminal_teacher.curriculum.models import Exercise
from terminal_teacher.verify import Attempt, Outcome, OutputMatchVerifier

_CURRICULUM_ROOT = Path(__file__).resolve().parent.parent / "terminal_teacher" / "curriculum"


def _all_exercises() -> list[Exercise]:
    curriculum = load_curriculum(_CURRICULUM_ROOT)
    return [exercise for lesson in curriculum.lessons for exercise in lesson.exercises]


def _exercise_id(exercise: Exercise) -> str:
    return exercise.id


def _should_fail_cases() -> list[tuple[Exercise, str]]:
    return [
        (exercise, command) for exercise in _all_exercises() for command in exercise.should_fail
    ]


def _should_fail_id(case: tuple[Exercise, str]) -> str:
    exercise, command = case
    return f"{exercise.id}::{command}"


@pytest.mark.parametrize("exercise", _all_exercises(), ids=_exercise_id)
def test_reference_solution_passes_its_own_verifier(exercise: Exercise) -> None:
    verdict = OutputMatchVerifier().verify(Attempt(command=exercise.solution), exercise)
    assert verdict.outcome is Outcome.PASS, (
        f"{exercise.id}: reference solution did not pass: {verdict.headline} - {verdict.detail}"
    )


@pytest.mark.parametrize("case", _should_fail_cases(), ids=_should_fail_id)
def test_should_fail_command_is_rejected(case: tuple[Exercise, str]) -> None:
    exercise, command = case
    verdict = OutputMatchVerifier().verify(Attempt(command=command), exercise)
    assert not verdict.passed, f"{exercise.id}: should_fail command was accepted: {command!r}"


def test_find_by_name_passes_with_find_fd_and_a_pipeline() -> None:
    """One exercise, three unrelated correct solutions, all accepted.

    Proves grading is by outcome, not by command shape: `find`, `fd`, and a
    `find | grep` pipeline all list the same markdown files and all pass.
    """
    exercises = {exercise.id: exercise for exercise in _all_exercises()}
    exercise = exercises["finding-things.find-by-name"]
    verifier = OutputMatchVerifier()

    for command in (
        "find reports -name '*.md'",
        "fd --extension md . reports",
        "find reports -type f | grep '\\.md$'",
    ):
        verdict = verifier.verify(Attempt(command=command), exercise)
        assert verdict.outcome is Outcome.PASS, f"{command!r} did not pass: {verdict.headline}"
