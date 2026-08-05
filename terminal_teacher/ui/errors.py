"""Named errors raised while managing the terminal and the status line."""

from __future__ import annotations


class UiError(Exception):
    """Base class for terminal restoration and status line failures."""


class TerminalTooSmallError(UiError):
    """The terminal is smaller than the minimum needed to reserve a status line.

    Identifies the terminal's actual size against the minimum required, so a
    cramped terminal fails with a usable message instead of silently eating
    most of the screen for chrome. Raised instead of an `assert`: `assert`
    statements are stripped when Python runs with `-O` or `PYTHONOPTIMIZE`
    set, which would silently remove this guard.
    """

    def __init__(self, rows: int, cols: int, min_rows: int, min_cols: int) -> None:
        self.rows = rows
        self.cols = cols
        self.min_rows = min_rows
        self.min_cols = min_cols
        super().__init__(
            f"terminal is {cols}x{rows}, smaller than the {min_cols}x{min_rows} "
            "minimum required to reserve a status line"
        )


class StatusLineNotReservedError(UiError):
    """A status line operation was attempted before `reserve` established a region.

    Identifies the attempted action, so calling `paint` or `resize` before
    `reserve` fails with a usable message instead of writing escape
    sequences against a region that was never set up.
    """

    def __init__(self, action: str) -> None:
        self.action = action
        super().__init__(f"cannot {action} the status line before reserve() is called")
