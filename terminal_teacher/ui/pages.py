"""The pages a session renders: concept, hint, verdict, and startup notices.

Each function is pure: it takes data and returns a string, with no I/O and no
terminal state of its own. Output is rendered with `rich` for layout but with
colour disabled, so the text is stable to assert on in tests and does not
fight the reserved status line with stray control sequences. The session
decides when and where to print what these return.
"""

from __future__ import annotations

import io

from rich.console import Console, RenderableType
from rich.panel import Panel
from rich.rule import Rule

from terminal_teacher.curriculum.models import Lesson

#: Width used when a page is rendered without a known terminal width. The
#: session passes the real column count; this is only the standalone default.
DEFAULT_WIDTH = 80

_OUTCOME_HEADLINES = {
    "pass": "Solved",
    "fail": "Not solved",
    "abandoned": "Left unsolved",
}


def _to_text(renderable: RenderableType, width: int) -> str:
    buffer = io.StringIO()
    console = Console(file=buffer, width=width, color_system=None, emoji=False)
    console.print(renderable)
    return buffer.getvalue()


def render_concept(lesson: Lesson, *, width: int = DEFAULT_WIDTH) -> str:
    """Render the concept page shown before a lesson's exercises."""
    parts = [
        _to_text(Rule(lesson.title), width),
        _to_text(lesson.concept.strip(), width),
        _to_text("Press any key to begin.", width),
    ]
    return "".join(parts)


def render_hint(hints: tuple[str, ...], index: int) -> str:
    """Render one hint by position; past the last hint, say there are no more."""
    if index >= len(hints):
        return "No more hints - you have seen them all."
    return f"Hint {index + 1}/{len(hints)}: {hints[index]}"


def render_verdict(
    *,
    outcome: str,
    learner_command: str,
    idiomatic: str,
    width: int = DEFAULT_WIDTH,
) -> str:
    """Render the verdict page shown after an exercise ends.

    Always shows the idiomatic solution. When the learner solved it with a
    different command, the page says so and points at the idiomatic form,
    teaching better shape without having failed them for not knowing it.
    """
    headline = _OUTCOME_HEADLINES.get(outcome, outcome)
    lines = [headline, ""]
    if learner_command.strip():
        lines.append(f"You ran:  {learner_command}")
    lines.append(f"Idiomatic solution:  {idiomatic}")
    if learner_command.strip() and learner_command.strip() != idiomatic.strip():
        lines.append("")
        lines.append("Your command works. The idiomatic form above is the shorter, clearer one.")
    body = "\n".join(lines)
    return _to_text(Panel(body, title="Verdict", expand=True), width)


def render_excluded_lessons(excluded: list[tuple[str, list[str]]]) -> str:
    """Render the startup notice for lessons skipped for missing binaries.

    Returns the empty string when nothing was excluded, so the caller can
    print it unconditionally without a blank notice appearing.
    """
    if not excluded:
        return ""
    lines = ["Some lessons were skipped because tools they need are not installed:"]
    for lesson_id, missing in excluded:
        lines.append(f"  - {lesson_id}: install {', '.join(missing)}")
    return "\n".join(lines) + "\n"
