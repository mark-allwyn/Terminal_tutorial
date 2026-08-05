"""Grade a learner's command by outcome, via replay in a pristine sandbox.

The public surface is small on purpose: an `Attempt` and an `Exercise` go into
a `Verifier`, and a `Verdict` comes out. `OutputMatchVerifier` is the only
verifier this version ships. The replay guard (`replay_rejection`) and the
normalization rules (`normalize_output`) are exposed so they can be tested
directly as well as through `verify`.
"""

from __future__ import annotations

from terminal_teacher.verify.attempt import Attempt
from terminal_teacher.verify.guard import DENY_LIST, replay_rejection
from terminal_teacher.verify.normalize import (
    IGNORE_TRAILING_WHITESPACE,
    SORT_LINES,
    normalize_output,
)
from terminal_teacher.verify.replay import ReplayResult, replay
from terminal_teacher.verify.verdict import Outcome, Verdict
from terminal_teacher.verify.verifier import OutputMatchVerifier, Verifier

__all__ = [
    "DENY_LIST",
    "IGNORE_TRAILING_WHITESPACE",
    "SORT_LINES",
    "Attempt",
    "OutputMatchVerifier",
    "Outcome",
    "ReplayResult",
    "Verdict",
    "Verifier",
    "normalize_output",
    "replay",
    "replay_rejection",
]
