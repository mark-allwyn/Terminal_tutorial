"""Named errors raised while establishing and running a PTY shell session."""

from __future__ import annotations


class ShellError(Exception):
    """Base class for PTY session and hook-channel failures."""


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
