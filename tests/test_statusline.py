"""Tests for the reserved status line.

Every assertion feeds the module's own escape-sequence output into a
`pyte.Screen`/`pyte.Stream` pair, then feeds subsequent content, and reads
back the rendered screen. This is the technique CONTEXT.md prescribes:
"feed pyte the app's own escapes then the forwarded child output, and check
row 1" - it lets the reserved line be asserted rather than eyeballed, and
never synchronises on terminal output the way a test waiting for a prompt
string would.
"""

from __future__ import annotations

import io

import pyte
import pytest

from terminal_teacher.ui.errors import StatusLineNotReservedError, TerminalTooSmallError
from terminal_teacher.ui.statusline import MIN_COLS, MIN_ROWS, StatusLine


def test_reserve_refuses_terminal_with_fewer_than_minimum_rows() -> None:
    status = StatusLine(io.StringIO())

    with pytest.raises(TerminalTooSmallError):
        status.reserve(rows=MIN_ROWS - 1, cols=MIN_COLS)


def test_reserve_refuses_terminal_with_fewer_than_minimum_columns() -> None:
    status = StatusLine(io.StringIO())

    with pytest.raises(TerminalTooSmallError):
        status.reserve(rows=MIN_ROWS, cols=MIN_COLS - 1)


def test_reserve_accepts_terminal_at_exactly_the_minimum_size() -> None:
    status = StatusLine(io.StringIO())

    status.reserve(rows=MIN_ROWS, cols=MIN_COLS)


def test_reserve_sets_scroll_region_to_rows_two_through_n() -> None:
    cols, rows = 80, 24
    stream = io.StringIO()
    status = StatusLine(stream)

    status.reserve(rows=rows, cols=cols)

    screen = pyte.Screen(cols, rows)
    pyte.Stream(screen).feed(stream.getvalue())
    # pyte's margins are 0-indexed and inclusive: row 2 through row `rows`
    # (1-indexed) is index 1 through index rows - 1.
    assert screen.margins is not None
    assert screen.margins.top == 1
    assert screen.margins.bottom == rows - 1


def test_reserve_places_cursor_at_top_left_of_the_new_region() -> None:
    cols, rows = 80, 24
    stream = io.StringIO()
    status = StatusLine(stream)

    status.reserve(rows=rows, cols=cols)

    screen = pyte.Screen(cols, rows)
    pyte.Stream(screen).feed(stream.getvalue())
    assert (screen.cursor.x, screen.cursor.y) == (0, 1)


def test_paint_before_reserve_raises_named_error() -> None:
    status = StatusLine(io.StringIO())

    with pytest.raises(StatusLineNotReservedError):
        status.paint("hello")


def test_paint_writes_status_text_to_row_one() -> None:
    cols, rows = 80, 24
    stream = io.StringIO()
    status = StatusLine(stream)
    status.reserve(rows=rows, cols=cols)

    status.paint("Exercise 3/12: find files by name")

    screen = pyte.Screen(cols, rows)
    pyte.Stream(screen).feed(stream.getvalue())
    assert "Exercise 3/12: find files by name" in screen.display[0]


def test_resize_recomputes_region_and_repaints_last_text() -> None:
    cols, rows = 80, 24
    stream = io.StringIO()
    status = StatusLine(stream)
    status.reserve(rows=rows, cols=cols)
    status.paint("ORIGINAL STATUS")

    # Clear row 1 the way a real terminal resize can, so this only passes
    # if `resize` actually repaints rather than relying on row 1 content
    # left over from the earlier `paint` call.
    stream.write("\x1b[1;1H\x1b[2K")

    new_rows = 15
    status.resize(rows=new_rows, cols=cols)

    screen = pyte.Screen(cols, new_rows)
    pyte.Stream(screen).feed(stream.getvalue())
    assert screen.margins is not None
    assert screen.margins.bottom == new_rows - 1
    assert "ORIGINAL STATUS" in screen.display[0]


def test_release_gives_back_the_full_window() -> None:
    cols, rows = 80, 10
    stream = io.StringIO()
    status = StatusLine(stream)
    status.reserve(rows=rows, cols=cols)
    status.paint("Exercise 3/12: find files by name")

    status.release()

    screen = pyte.Screen(cols, rows)
    pyte_stream = pyte.Stream(screen)
    pyte_stream.feed(stream.getvalue())
    assert screen.margins is None

    # With the region released, row 1 is no longer protected: enough
    # content to scroll the whole window now overwrites it too.
    for i in range(40):
        pyte_stream.feed(f"line {i}\r\n")
    assert "Exercise 3/12: find files by name" not in screen.display[0]


def test_paint_truncates_text_wider_than_the_terminal_to_avoid_wrapping() -> None:
    cols, rows = MIN_COLS, MIN_ROWS
    stream = io.StringIO()
    status = StatusLine(stream)
    status.reserve(rows=rows, cols=cols)

    stream.write("EXISTING")
    status.paint("X" * (cols + 20))

    screen = pyte.Screen(cols, rows)
    pyte.Stream(screen).feed(stream.getvalue())
    assert "EXISTING" in screen.display[1]


def test_paint_does_not_disturb_content_cursor_in_the_scroll_region() -> None:
    cols, rows = 80, 24
    stream = io.StringIO()
    status = StatusLine(stream)
    status.reserve(rows=rows, cols=cols)

    # Content the app itself forwards into the scrolling region, written
    # directly to the same stream, exactly as the byte proxy will once
    # that layer exists.
    stream.write("abc")
    status.paint("STATUS")
    stream.write("def")

    screen = pyte.Screen(cols, rows)
    pyte.Stream(screen).feed(stream.getvalue())
    assert "abcdef" in screen.display[1]
    assert (screen.cursor.x, screen.cursor.y) == (6, 1)


def test_status_text_survives_content_scrolling_beneath_it() -> None:
    cols, rows = 80, 10
    stream = io.StringIO()
    status = StatusLine(stream)
    status.reserve(rows=rows, cols=cols)
    status.paint("Exercise 3/12: find files by name")

    screen = pyte.Screen(cols, rows)
    pyte_stream = pyte.Stream(screen)
    pyte_stream.feed(stream.getvalue())

    # Far more lines than fit in the region (rows - 1), so this only
    # passes if row 1 is actually protected from the forwarded content
    # scrolling underneath it.
    for i in range(40):
        pyte_stream.feed(f"line {i}\r\n")

    assert "Exercise 3/12: find files by name" in screen.display[0]
