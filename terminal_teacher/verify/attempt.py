"""One command the learner ran, as handed to a verifier.

The verifier re-runs `command` itself, in a pristine copy of the exercise's
practice tree, so an `Attempt` carries only what is needed to reproduce that
run faithfully: the command text and the directory it ran in, relative to the
sandbox root. The command's live stdout and exit code are deliberately not
carried here, because live output from the learner's real shell is exactly
what the replay grading model refuses to trust.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Attempt:
    """A learner's command plus the sandbox-relative directory it ran in."""

    command: str
    cwd: str = "."
