"""Tests for the startup banner and its narrow-terminal fallback."""

from __future__ import annotations

from terminal_teacher.ui.banner import BANNER_MIN_COLS, render_banner


def test_wide_terminal_gets_the_multiline_art() -> None:
    art = render_banner(cols=BANNER_MIN_COLS)
    assert "\n" in art
    assert art != "Terminal Teacher"


def test_narrow_terminal_gets_compact_fallback() -> None:
    assert render_banner(cols=BANNER_MIN_COLS - 1) == "Terminal Teacher"


def test_art_is_aligned_and_fits_its_declared_width() -> None:
    lines = render_banner(cols=BANNER_MIN_COLS).splitlines()
    assert max(len(line) for line in lines) == BANNER_MIN_COLS
    # A framed banner has every line the same width, so the borders line up.
    assert len({len(line) for line in lines}) == 1
