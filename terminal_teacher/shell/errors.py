"""Named errors raised while establishing and running a PTY shell session."""

from __future__ import annotations

from terminal_teacher.ui.errors import TerminalTooSmallError


class ShellError(Exception):
    """Base class for PTY session and hook-channel failures."""


class ShellTerminalTooSmallError(TerminalTooSmallError):
    """`TerminalTooSmallError`, worded for a shell-mode refusal.

    A subclass, not a new base error: existing callers that catch
    `TerminalTooSmallError` (the reserved-status-line refusal `ui/`
    raises) still catch this too, since a terminal too small to host a
    shell session is the same underlying condition `ui/errors.py` already
    names, just encountered before any status line exists to reserve.
    Only the message differs, so a caller reading it is not told about a
    status line when the actual refusal is about starting or resizing a
    shell session.
    """

    def __init__(self, rows: int, cols: int, min_rows: int, min_cols: int) -> None:
        super().__init__(rows, cols, min_rows, min_cols)
        self.args = (
            f"terminal is {cols}x{rows}, smaller than the {min_cols}x{min_rows} "
            "minimum required to start a shell session",
        )


class SessionNotStartedError(ShellError):
    """A session operation was attempted before `start` established the child.

    Identifies the attempted action, so calling `resize` or `send` before
    `start` fails with a usable message instead of writing to a file
    descriptor that was never opened.
    """

    def __init__(self, action: str) -> None:
        self.action = action
        super().__init__(f"cannot {action} before start() has established the session")


class HooksNeverFiredError(ShellError):
    """No handshake arrived even from the minimal fallback zshrc.

    Raised instead of silently starting a session that has no way to
    report what the learner typed: a session with no working hook channel
    cannot grade anything, and running it anyway would fail the learner by
    omission rather than by a message that explains why. Identifies both
    timeouts that were exhausted, so the failure names how long each of the
    two attempts (the learner's own config, then the minimal fallback) was
    given.
    """

    def __init__(self, *, real_config_timeout: float, fallback_timeout: float) -> None:
        self.real_config_timeout = real_config_timeout
        self.fallback_timeout = fallback_timeout
        super().__init__(
            "no handshake arrived from the shell hooks, even from the minimal "
            f"fallback zshrc: waited {real_config_timeout}s against the learner's "
            f"own config and {fallback_timeout}s against the fallback"
        )
