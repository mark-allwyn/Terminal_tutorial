"""The startup banner, shown once when a session begins.

The banner is framed programmatically from its title lines, so the border
always lines up regardless of how the title is edited. When the terminal is
narrower than the framed art, `render_banner` returns a compact single-line
name instead, so the banner never wraps into an unreadable mess on a small
window.
"""

from __future__ import annotations

#: The title lines, centred inside the frame. The middle empty line is a
#: deliberate gap between the name and the tagline.
_TITLE_LINES = (
    "T E R M I N A L   T E A C H E R",
    "",
    "find things at the command line",
)

#: Horizontal padding between the frame and the widest title line.
_H_PADDING = 4

#: The compact fallback, shown when the terminal is narrower than the art.
_COMPACT = "Terminal Teacher"


def _framed(lines: tuple[str, ...]) -> str:
    content_width = max(len(line) for line in lines)
    inner_width = content_width + 2 * _H_PADDING
    border = "+" + "=" * inner_width + "+"
    blank = "|" + " " * inner_width + "|"
    body = [border, blank]
    for line in lines:
        body.append("|" + " " * _H_PADDING + line.center(content_width) + " " * _H_PADDING + "|")
    body.append(blank)
    body.append(border)
    return "\n".join(body)


#: The full framed banner.
BANNER = _framed(_TITLE_LINES)

#: The minimum terminal width the framed banner needs; below this,
#: `render_banner` returns the compact fallback.
BANNER_MIN_COLS = max(len(line) for line in BANNER.splitlines())


def render_banner(cols: int) -> str:
    """Return the framed banner if it fits `cols`, else the compact name."""
    if cols >= BANNER_MIN_COLS:
        return BANNER
    return _COMPACT
