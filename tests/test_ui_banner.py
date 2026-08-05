"""Tests for the startup banner and its narrow-terminal fallback."""

from __future__ import annotations

from terminal_teacher.ui.banner import BANNER_MIN_COLS, render_banner


def test_wide_terminal_gets_the_multiline_wordmark() -> None:
    art = render_banner(cols=BANNER_MIN_COLS)
    assert "\n" in art
    assert art != "Terminal Teacher"
    assert "█" in art  # drawn from the block font


def test_narrow_terminal_gets_the_compact_fallback() -> None:
    assert render_banner(cols=BANNER_MIN_COLS - 1) == "Terminal Teacher"


def test_wordmark_fits_within_its_declared_width() -> None:
    lines = render_banner(cols=BANNER_MIN_COLS).splitlines()
    assert max(len(line) for line in lines) == BANNER_MIN_COLS
