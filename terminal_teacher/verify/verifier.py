"""The verifier protocol and the one verifier this version ships.

`OutputMatchVerifier` grades by outcome: it replays the learner's command and
the lesson's reference solution in two separate pristine copies of the same
practice tree, then compares their stdout under the exercise's normalization
rules and their exit codes. A correct outcome passes regardless of how it was
reached, which is the whole point of grading by result rather than by matching
the command text.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from terminal_teacher.curriculum.models import Exercise
from terminal_teacher.sandbox import build_sandbox, teardown_sandbox
from terminal_teacher.verify.attempt import Attempt
from terminal_teacher.verify.guard import replay_rejection
from terminal_teacher.verify.normalize import normalize_output
from terminal_teacher.verify.replay import ReplayResult, replay
from terminal_teacher.verify.verdict import Outcome, Verdict

#: Default ceiling on any single replay. A grading command that runs longer
#: than this is treated as an environmental problem, not a wrong answer.
DEFAULT_TIMEOUT_SECONDS = 10.0


@runtime_checkable
class Verifier(Protocol):
    """Grades one `Attempt` against one `Exercise`."""

    def verify(self, attempt: Attempt, exercise: Exercise) -> Verdict: ...


@dataclass(frozen=True, slots=True)
class OutputMatchVerifier:
    """Grades by comparing replayed stdout and exit code against the reference.

    `now` fixes the sandbox build time so the learner's copy and the reference
    copy are materialized from an identical tree - the same seeded contents and
    the same mtimes relative to build time - which is what makes an
    mtime-sensitive task like "modified in the last day" compare fairly.
    `timeout` bounds each replay.
    """

    now: Callable[[], float] = field(default=time.time)
    timeout: float = DEFAULT_TIMEOUT_SECONDS

    def verify(self, attempt: Attempt, exercise: Exercise) -> Verdict:
        rejection = replay_rejection(attempt.command)
        if rejection is not None:
            return Verdict(
                Outcome.FAIL,
                "That command was not run",
                f"The grader refused to replay it because it {rejection}.",
            )

        build_time = self.now()
        base = build_sandbox(exercise.recipe, now=lambda: build_time)
        try:
            user = replay(attempt.command, base, cwd=attempt.cwd, timeout=self.timeout)
            reference = replay(exercise.solution, base, cwd=".", timeout=self.timeout)
        finally:
            teardown_sandbox(base)

        return self._grade(user, reference, exercise)

    def _grade(self, user: ReplayResult, reference: ReplayResult, exercise: Exercise) -> Verdict:
        if reference.unverifiable:
            return Verdict(
                Outcome.UNVERIFIABLE,
                "Could not verify this exercise",
                f"The reference solution could not be replayed here: {_why(reference)}.",
            )
        if user.unverifiable:
            return Verdict(
                Outcome.UNVERIFIABLE,
                "Could not verify your command",
                f"The grader could not replay it: {_why(user)}.",
            )

        user_output = normalize_output(user.stdout, exercise.normalize)
        reference_output = normalize_output(reference.stdout, exercise.normalize)
        if user_output == reference_output and user.exit_code == reference.exit_code:
            return Verdict(Outcome.PASS, "Correct")

        return Verdict(
            Outcome.FAIL,
            "Not quite",
            "That command's output did not match the expected result.",
        )


def _why(result: ReplayResult) -> str:
    """Explain an unverifiable replay for a verdict's detail line."""
    if result.reason is not None:
        return result.reason
    return "the command was not found"
