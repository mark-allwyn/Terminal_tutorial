"""The reserved top line of the terminal, holding the current task.

`StatusLine` reserves rows 2..N as the scroll region via `DECSTBM`
(`CSI Pt ; Pb r`), leaving row 1 free for status text that survives
whatever the app forwards into the scrolling region beneath it. All
writes go through an injectable stream rather than `sys.stdout` directly,
which is what lets a test feed the module's own output into a `pyte`
screen and assert on row 1 without ever synchronising on terminal output.
"""

from __future__ import annotations

import sys
from typing import TextIO

from terminal_teacher.ui.errors import StatusLineNotReservedError, TerminalTooSmallError

#: Minimum rows a terminal must have before a status line will be reserved.
#: Below this, giving up an entire row to chrome eats too much of the
#: screen to be worth it: at 10 rows, the status line is 10% of the
#: display and 9 rows remain for actual shell content, which is the
#: smallest window that still reads as "a terminal" rather than "a
#: notification banner with a shell attached".
MIN_ROWS = 10

#: Minimum columns a terminal must have before a status line will be
#: reserved. 40 columns is enough to show a representative status line
#: (e.g. "Exercise 3/12: find files by name") without wrapping onto row 2,
#: which would corrupt the one-row illusion the scroll region exists to
#: protect.
MIN_COLS = 40


def _require_minimum_size(rows: int, cols: int) -> None:
    if rows < MIN_ROWS or cols < MIN_COLS:
        raise TerminalTooSmallError(rows, cols, MIN_ROWS, MIN_COLS)


class StatusLine:
    """Owns the reserved top row of the terminal and its scroll region.

    `reserve` sets up the region; `paint` writes text to row 1 without
    disturbing wherever the app's own cursor sits inside the scrolling
    region; `resize` recomputes the region for a new terminal size and
    repaints the last text; `release` gives the full window back.
    """

    def __init__(self, stream: TextIO = sys.stdout) -> None:
        self._stream = stream
        self._rows: int | None = None
        self._cols: int | None = None
        self._last_text = ""

    def reserve(self, rows: int, cols: int) -> None:
        """Reserve rows 2..`rows` as the scroll region, leaving row 1 free.

        Raises `TerminalTooSmallError` instead of reserving a line that
        would eat too much of a cramped terminal; see `MIN_ROWS`/`MIN_COLS`.
        """
        self._set_region(rows, cols)

    def resize(self, rows: int, cols: int) -> None:
        """Recompute the scroll region for a new terminal size and repaint.

        Called on `SIGWINCH`. Raises `TerminalTooSmallError` on the same
        terms as `reserve`. The last text passed to `paint` is written
        again after the region is recomputed, since a `DECSTBM` resize can
        redraw the screen and would otherwise leave row 1 blank until the
        next unrelated status change.
        """
        self._set_region(rows, cols)
        self.paint(self._last_text)

    def _set_region(self, rows: int, cols: int) -> None:
        _require_minimum_size(rows, cols)
        self._rows, self._cols = rows, cols
        # Set the scroll region, then explicitly home the cursor to its
        # top-left corner: real terminals do not consistently home the
        # cursor there themselves on DECSTBM, so later writes into the
        # region - and the position `paint` saves and restores around its
        # own write - must not depend on that.
        self._stream.write(f"\x1b[2;{rows}r\x1b[2;1H")
        self._stream.flush()

    def paint(self, text: str) -> None:
        """Write `text` to row 1 without disturbing the app's cursor position.

        Raises `StatusLineNotReservedError` if called before `reserve`.
        Saves the cursor position (`DECSC`), moves to row 1, clears the
        line, writes `text`, then restores the saved position (`DECRC`):
        wherever the app's own output left the cursor inside the scrolling
        region, it is exactly where the cursor ends up after this call.
        `text` is truncated to the terminal's width: writing past the last
        column would wrap onto row 2, corrupting whatever the app has
        forwarded into the scrolling region there.
        """
        if self._rows is None or self._cols is None:
            raise StatusLineNotReservedError("paint")
        self._last_text = text
        visible = text[: self._cols]
        self._stream.write(f"\x1b7\x1b[1;1H\x1b[2K{visible}\x1b8")
        self._stream.flush()

    def release(self) -> None:
        """Give the full window back as the scroll region.

        Always emits the full-window reset regardless of current state,
        mirroring the idempotent style of `TerminalGuard`'s restoration:
        callable even if nothing was ever reserved.
        """
        self._rows = self._cols = None
        self._stream.write("\x1b[r")
        self._stream.flush()
