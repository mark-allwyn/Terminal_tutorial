"""The result of grading one attempt.

A `Verdict` carries a pass flag (via `outcome`), a short headline, and
optional detail. `UNVERIFIABLE` is a distinct third outcome, kept separate
from `FAIL` so a replay that failed for environmental reasons is never
attributed to the learner or recorded as a failure.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass


class Outcome(enum.Enum):
    """The three ways grading can end.

    `PASS` and `FAIL` are judgements about the learner's command. `UNVERIFIABLE`
    is not a judgement at all: it means the grading replay could not produce a
    trustworthy result, so nothing can be said about the command either way.
    """

    PASS = "pass"
    FAIL = "fail"
    UNVERIFIABLE = "unverifiable"


@dataclass(frozen=True, slots=True)
class Verdict:
    """A graded outcome with a human-readable headline and optional detail."""

    outcome: Outcome
    headline: str
    detail: str | None = None

    @property
    def passed(self) -> bool:
        """True only when the attempt produced the correct outcome."""
        return self.outcome is Outcome.PASS

    @property
    def unverifiable(self) -> bool:
        """True when grading could not run, so the attempt is neither pass nor fail."""
        return self.outcome is Outcome.UNVERIFIABLE
