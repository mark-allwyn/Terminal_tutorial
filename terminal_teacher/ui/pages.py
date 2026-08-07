"""The pages a session renders: concept, hint, verdict, and startup notices.

Each function is pure: it takes data and returns a string, with no I/O and no
terminal state of its own. Prose is written as Markdown by the lesson author
and rendered with `rich`, so an inline `code` span or a fenced example block
becomes styled text rather than literal backticks. Colour is on, which is what
the session forwards to the real terminal; tests strip the colour before
asserting, so they read the words without depending on the escape codes.
"""

from __future__ import annotations

import io

from rich.console import Console, Group, RenderableType
from rich.markdown import Markdown
from rich.panel import Panel
from rich.rule import Rule
from rich.text import Text

from terminal_teacher.curriculum.models import Lesson

#: Width used when a page is rendered without a known terminal width. The
#: session passes the real column count; this is only the standalone default.
DEFAULT_WIDTH = 80

#: Colour, headline, and border for each outcome on the verdict page.
_VERDICT_STYLE = {
    "pass": ("bold green", "✓  Solved", "green"),
    "fail": ("bold red", "✗  Not solved", "red"),
    "abandoned": ("bold yellow", "–  Left unsolved", "yellow"),
}


def _to_text(renderable: RenderableType, width: int) -> str:
    buffer = io.StringIO()
    console = Console(file=buffer, width=width, color_system="256", emoji=False)
    console.print(renderable)
    return buffer.getvalue()


def render_concept(lesson: Lesson, *, width: int = DEFAULT_WIDTH) -> str:
    """Render the concept page shown before a lesson's exercises.

    The lesson's own prose teaches the tools; around it the page frames how
    the trainer works and what the in-shell controls are, so the very first
    screen orients the learner without them having to discover it.
    """
    group = Group(
        Rule(Text(f" {lesson.title} ", style="bold cyan"), style="cyan"),
        Text(""),
        Markdown(lesson.concept.strip()),
        Text(""),
        Rule(style="dim"),
        Text(""),
        Text(
            "You practise in your own shell, inside a throwaway folder - nothing real is "
            "touched. You are graded on the result, not the wording, so any command that "
            "gives the right answer passes.",
            style="dim",
        ),
        Text(""),
        Text("Controls  (type these at the prompt)", style="bold"),
        Text.assemble(("  hint    ", "bold cyan"), ("a nudge when you are stuck", "dim")),
        Text.assemble(("  finish  ", "bold cyan"), ("reveal the answer and move on", "dim")),
        Text.assemble(("  skip    ", "bold cyan"), ("give up on this task and move on", "dim")),
        Text.assemble(("  quit    ", "bold cyan"), ("leave the tutorial", "dim")),
        Text(""),
        Text("Press any key to begin.", style="bold green"),
    )
    return _to_text(group, width)


def render_hint(hints: tuple[str, ...], index: int, *, width: int = DEFAULT_WIDTH) -> str:
    """Render one hint by position; past the last hint, say there are no more."""
    if index >= len(hints):
        return _to_text(Text("No more hints - you have seen them all.", style="yellow"), width)
    label = Text(f"Hint {index + 1} of {len(hints)}", style="bold yellow")
    return _to_text(Group(label, Markdown(hints[index])), width)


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
    style, headline, border = _VERDICT_STYLE.get(outcome, ("bold", outcome, "white"))
    lines: list[RenderableType] = [Text(headline, style=style), Text("")]
    if outcome == "pass":
        if learner_command.strip():
            lines.append(Text.assemble(("You ran         ", "dim"), (learner_command, "cyan")))
        lines.append(Text.assemble(("Idiomatic form  ", "dim"), (idiomatic, "bold cyan")))
        if learner_command.strip() and learner_command.strip() != idiomatic.strip():
            lines.append(Text(""))
            lines.append(
                Text(
                    "Your command works; the idiomatic form above is shorter and clearer.",
                    style="italic",
                )
            )
    else:
        # Not solved (skipped, finished, abandoned): show the answer plainly,
        # and never claim the learner's command worked.
        lines.append(Text.assemble(("The answer      ", "dim"), (idiomatic, "bold cyan")))
        if learner_command.strip():
            lines.append(Text.assemble(("You last tried  ", "dim"), (learner_command, "cyan")))
    panel = Panel(Group(*lines), title="Verdict", border_style=border, expand=True, padding=(1, 2))
    return _to_text(panel, width)


def render_excluded_lessons(excluded: list[tuple[str, list[str]]]) -> str:
    """Render the startup notice for lessons skipped for missing binaries.

    Returns the empty string when nothing was excluded, so the caller can
    print it unconditionally without a blank notice appearing.
    """
    if not excluded:
        return ""
    lines: list[RenderableType] = [
        Text("Some lessons were skipped because tools they need are not installed:", style="yellow")
    ]
    for lesson_id, missing in excluded:
        lines.append(
            Text.assemble(
                ("  - ", "yellow"),
                (lesson_id, "bold"),
                ("  install ", "dim"),
                (", ".join(missing), "bold yellow"),
            )
        )
    return _to_text(Group(*lines), DEFAULT_WIDTH)
