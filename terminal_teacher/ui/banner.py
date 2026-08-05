"""The startup banner, shown once when a session begins.

The wordmark is drawn from a small built-in block font rather than a
hand-typed string, so the letters always line up: each glyph is a fixed-size
grid and a row of the banner is just those grids concatenated. When the
terminal is narrower than the art, `render_banner` returns a compact
single-line name instead, so the banner never wraps into an unreadable mess.
"""

from __future__ import annotations

#: A 5-row block font, filled with a solid block so the letters read as a
#: wordmark rather than as punctuation. Every glyph is exactly `_GLYPH_WIDTH`
#: columns wide, which is what lets rows be concatenated without measuring.
_FILL = "█"
_GLYPH_HEIGHT = 5
_GLYPH_WIDTH = 5

_FONT: dict[str, tuple[str, ...]] = {
    "T": ("█████", "  █  ", "  █  ", "  █  ", "  █  "),
    "E": ("█████", "█    ", "███  ", "█    ", "█████"),
    "R": ("████ ", "█   █", "████ ", "█  █ ", "█   █"),
    "M": ("█   █", "██ ██", "█ █ █", "█   █", "█   █"),
    "I": ("█████", "  █  ", "  █  ", "  █  ", "█████"),
    "N": ("█   █", "██  █", "█ █ █", "█  ██", "█   █"),
    "A": (" ███ ", "█   █", "█████", "█   █", "█   █"),
    "L": ("█    ", "█    ", "█    ", "█    ", "█████"),
    "C": (" ████", "█    ", "█    ", "█    ", " ████"),
    "H": ("█   █", "█   █", "█████", "█   █", "█   █"),
    " ": ("     ", "     ", "     ", "     ", "     "),
}

#: One blank column between glyphs so the letters do not touch.
_LETTER_GAP = 1

#: The tagline under the wordmark.
_TAGLINE = "find things at the command line"

#: The compact fallback, shown when the terminal is narrower than the art.
_COMPACT = "Terminal Teacher"


def _render_word(word: str) -> list[str]:
    rows = [""] * _GLYPH_HEIGHT
    gap = " " * _LETTER_GAP
    for index, char in enumerate(word):
        glyph = _FONT[char.upper()]
        for row in range(_GLYPH_HEIGHT):
            rows[row] += (gap if index else "") + glyph[row]
    return rows


def _center(line: str, width: int) -> str:
    return line.center(width)


def _build_banner() -> tuple[str, int]:
    top = _render_word("TERMINAL")
    bottom = _render_word("TEACHER")
    inner_width = max(len(top[0]), len(bottom[0]), len(_TAGLINE))
    lines: list[str] = []
    lines.extend(_center(row, inner_width) for row in top)
    lines.append("")
    lines.extend(_center(row, inner_width) for row in bottom)
    lines.append("")
    lines.append(_center(_TAGLINE, inner_width))
    return "\n".join(lines), inner_width


#: The assembled wordmark and the width it needs.
BANNER, BANNER_MIN_COLS = _build_banner()


def render_banner(cols: int) -> str:
    """Return the wordmark if it fits `cols`, else the compact name."""
    if cols >= BANNER_MIN_COLS:
        return BANNER
    return _COMPACT
