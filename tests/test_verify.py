"""Tests for the verifier: normalization, the replay guard, and output matching.

Every assertion goes through the public surface of `terminal_teacher.verify`
(`normalize_output`, `replay_rejection`, `OutputMatchVerifier.verify`), never
against internals, so the replay machinery can be restructured without
rewriting these tests. Reference solutions and attempts are run live under a
real shell, exactly as they are in a session; nothing here is mocked.
"""

from __future__ import annotations

from terminal_teacher.curriculum.models import Exercise, Recipe, RecipeFile
from terminal_teacher.verify import (
    Attempt,
    Outcome,
    OutputMatchVerifier,
    normalize_output,
    replay_rejection,
)


def _exercise(
    solution: str,
    *,
    files: tuple[RecipeFile, ...] = (),
    normalize: tuple[str, ...] = (),
) -> Exercise:
    """Build a minimal output_match exercise backed by a tiny recipe."""
    recipe = Recipe(name="unit-recipe", files=files)
    return Exercise(
        id="unit.exercise",
        type="output_match",
        task="unit task",
        recipe=recipe,
        solution=solution,
        normalize=normalize,
        hints=("a hint",),
        should_fail=(),
    )


_TWO_FILES = (
    RecipeFile(path="alpha.txt", content="a\n"),
    RecipeFile(path="beta.txt", content="b\n"),
)


# --- normalize_output ------------------------------------------------------


def test_normalize_defaults_to_exact_match() -> None:
    assert normalize_output("b\na\n", ()) == "b\na\n"


def test_normalize_sort_lines_orders_lines() -> None:
    assert normalize_output("b\na\nc\n", ("sort_lines",)) == "a\nb\nc"


def test_normalize_ignore_trailing_whitespace_strips_each_line() -> None:
    assert normalize_output("a  \nb\t\n", ("ignore_trailing_whitespace",)) == "a\nb"


# --- replay_rejection (the guard) ------------------------------------------


def test_guard_allows_an_ordinary_relative_command() -> None:
    assert replay_rejection("find reports -name '*.md'") is None


def test_guard_refuses_sudo() -> None:
    reason = replay_rejection("sudo find reports -name '*.md'")
    assert reason is not None
    assert "sudo" in reason


def test_guard_refuses_a_denied_command() -> None:
    reason = replay_rejection("rm -rf reports")
    assert reason is not None
    assert "rm" in reason


def test_guard_refuses_an_absolute_path() -> None:
    reason = replay_rejection("cat /etc/passwd")
    assert reason is not None


def test_guard_refuses_a_home_path() -> None:
    reason = replay_rejection("cat ~/.zshrc")
    assert reason is not None


def test_guard_refuses_parent_traversal() -> None:
    reason = replay_rejection("find ../../ -name secrets")
    assert reason is not None


# --- OutputMatchVerifier.verify --------------------------------------------


def test_reference_solution_passes_itself() -> None:
    exercise = _exercise("find . -type f", files=_TWO_FILES, normalize=("sort_lines",))
    verdict = OutputMatchVerifier().verify(Attempt(command="find . -type f"), exercise)
    assert verdict.outcome is Outcome.PASS
    assert verdict.passed


def test_equivalent_command_with_different_order_passes_under_sort_lines() -> None:
    exercise = _exercise("find . -type f", files=_TWO_FILES, normalize=("sort_lines",))
    # Reverse the discovery order; sort_lines makes the two equivalent.
    verdict = OutputMatchVerifier().verify(Attempt(command="find . -type f | sort -r"), exercise)
    assert verdict.outcome is Outcome.PASS


def test_wrong_output_fails_without_being_unverifiable() -> None:
    exercise = _exercise("find . -type f", files=_TWO_FILES, normalize=("sort_lines",))
    verdict = OutputMatchVerifier().verify(Attempt(command="find . -name 'nope'"), exercise)
    assert verdict.outcome is Outcome.FAIL
    assert not verdict.passed
    assert not verdict.unverifiable


def test_matching_output_but_different_exit_code_fails() -> None:
    # Both produce empty stdout; only the exit code differs, proving exit
    # code is part of the comparison.
    exercise = _exercise("true", files=_TWO_FILES)
    verdict = OutputMatchVerifier().verify(Attempt(command="false"), exercise)
    assert verdict.outcome is Outcome.FAIL


def test_guard_rejection_surfaces_as_a_failed_verdict_not_unverifiable() -> None:
    exercise = _exercise("find . -type f", files=_TWO_FILES, normalize=("sort_lines",))
    verdict = OutputMatchVerifier().verify(Attempt(command="sudo find . -type f"), exercise)
    assert verdict.outcome is Outcome.FAIL
    assert not verdict.unverifiable
    assert "sudo" in (verdict.headline + (verdict.detail or ""))


def test_unknown_command_is_unverifiable_not_a_failure() -> None:
    exercise = _exercise("find . -type f", files=_TWO_FILES, normalize=("sort_lines",))
    verdict = OutputMatchVerifier().verify(Attempt(command="totallynotacommand_xyz ."), exercise)
    assert verdict.outcome is Outcome.UNVERIFIABLE
    assert verdict.unverifiable
    assert not verdict.passed


def test_a_replay_that_times_out_is_unverifiable() -> None:
    exercise = _exercise("find . -type f", files=_TWO_FILES, normalize=("sort_lines",))
    verdict = OutputMatchVerifier(timeout=0.3).verify(Attempt(command="sleep 3"), exercise)
    assert verdict.outcome is Outcome.UNVERIFIABLE
