"""Terminal ownership: termios snapshot/restoration and the reserved status line.

`TerminalGuard` is the single context manager that owns every terminal
mutation the app makes; nothing else in the app is meant to emit escape
sequences that change terminal state. `StatusLine` reserves the scroll
region that keeps row 1 free for the status text.
"""

from terminal_teacher.ui.errors import (
    StatusLineNotReservedError,
    TerminalTooSmallError,
    UiError,
)
from terminal_teacher.ui.statusline import MIN_COLS, MIN_ROWS, StatusLine
from terminal_teacher.ui.terminal import TerminalGuard, restore_terminal_escapes

__all__ = [
    "MIN_COLS",
    "MIN_ROWS",
    "StatusLine",
    "StatusLineNotReservedError",
    "TerminalGuard",
    "TerminalTooSmallError",
    "UiError",
    "restore_terminal_escapes",
]
