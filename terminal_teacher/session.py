"""The run loop that ties every layer into a session the learner runs.

`run_session` prints the banner, excludes lessons whose tools are missing,
and then, for each remaining lesson, shows the concept and sets each exercise
in the learner's real zsh inside a disposable sandbox. Each completed command
is graded as it arrives by the output-match verifier; a passing command ends
the exercise immediately, `hint` escalates hints, `skip` abandons it as a
failure, `finish` ends it, and the learner ending the shell themselves is
treated as abandonment rather than failure. Every exercise ends with a verdict
page and a row written to the progress store.

The loop owns forwarding the learner's keystrokes to the child; the shell's
own drain thread forwards the child's output the other way. Terminal
restoration stays with `ui.terminal.TerminalGuard`, wired up by the caller;
this module only toggles raw mode around the interactive phase and undoes that
toggle itself.
"""

from __future__ import annotations

import enum
import os
import random
import select
import shutil
import termios
import time
import tty
from collections.abc import Callable
from pathlib import Path

from terminal_teacher import diagnostics
from terminal_teacher.curriculum.models import Curriculum, Exercise, Lesson
from terminal_teacher.progress import AttemptRecord, ProgressStore
from terminal_teacher.sandbox import build_sandbox, teardown_sandbox
from terminal_teacher.shell.hooks import CommandReport
from terminal_teacher.shell.pty_session import PtySession
from terminal_teacher.ui import MIN_COLS, MIN_ROWS, StatusLine
from terminal_teacher.ui.banner import render_banner
from terminal_teacher.ui.pages import (
    render_concept,
    render_excluded_lessons,
    render_hint,
    render_verdict,
)
from terminal_teacher.verify import Attempt, OutputMatchVerifier, Verifier
from terminal_teacher.verify import Outcome as VerifyOutcome

#: The in-shell control commands, defined as no-op functions in the generated
#: zshrc so the learner can type them at the real prompt. `finish` stands in
#: for "done", which is a zsh reserved word.
HINT = "hint"
SKIP = "skip"
FINISH = "finish"
QUIT = "quit"
CONTROL_COMMANDS = frozenset({HINT, SKIP, FINISH, QUIT})

#: How often the input loop wakes to poll for hook reports and child exit
#: while no keystroke is waiting.
_POLL_TIMEOUT = 0.05


class SessionOutcome(enum.Enum):
    """How an exercise ended, as recorded against the learner."""

    PASS = "pass"
    FAIL = "fail"
    ABANDONED = "abandoned"


def relative_cwd(report_cwd: str, sandbox_root: Path) -> str:
    """Express a report's absolute cwd relative to the sandbox root.

    The verifier replays in a fresh copy of the sandbox and needs the
    sandbox-relative directory the command ran in. Both sides are resolved
    first, so the macOS `/tmp` -> `/private/tmp` symlink does not make an
    in-sandbox directory look outside it. A cwd that genuinely escapes the
    sandbox falls back to the root, which is where every shipped exercise's
    commands run from anyway.
    """
    root = os.path.realpath(str(sandbox_root))
    here = os.path.realpath(report_cwd)
    relative = os.path.relpath(here, root)
    if relative == "." or not relative.startswith(".."):
        return relative
    return "."


def partition_lessons(
    lessons: list[Lesson],
) -> tuple[list[Lesson], list[tuple[str, list[str]]]]:
    """Split lessons into those runnable now and those missing a binary.

    A lesson is runnable only when every binary in its `requires` list is on
    the path. The excluded list pairs each skipped lesson's id with the
    binaries it is missing, so startup can name exactly what to install.
    """
    kept: list[Lesson] = []
    excluded: list[tuple[str, list[str]]] = []
    for lesson in lessons:
        missing = [binary for binary in lesson.requires if shutil.which(binary) is None]
        if missing:
            excluded.append((lesson.id, missing))
        else:
            kept.append(lesson)
    return kept, excluded


def _shuffled_plan(lessons: list[Lesson], rng: random.Random) -> list[tuple[Lesson, Exercise]]:
    """Flatten lessons into (lesson, exercise) pairs, exercises shuffled.

    Lessons keep their order so each concept is still shown once before its
    own exercises; only the exercises within a lesson are shuffled, so the
    order the learner meets them differs from session to session.
    """
    plan: list[tuple[Lesson, Exercise]] = []
    for lesson in lessons:
        exercises = list(lesson.exercises)
        rng.shuffle(exercises)
        plan.extend((lesson, exercise) for exercise in exercises)
    return plan


def run_session(
    *,
    curriculum: Curriculum,
    store: ProgressStore,
    stdin_fd: int,
    stdout_fd: int,
    real_zshrc: Path,
    verifier: Verifier | None = None,
    clock: Callable[[], float] = time.monotonic,
    rng: random.Random | None = None,
) -> None:
    """Drive a full session over the given terminal file descriptors.

    `real_zshrc` is threaded to the shell so a test can inject a hermetic
    config; `verifier`, `clock`, and `rng` are injectable for the same reason.
    Exercises within a lesson are shuffled with `rng`, so the order differs
    each session; pass a seeded `random.Random` to make it repeatable. The
    caller is responsible for terminal restoration via `TerminalGuard`; raw
    mode is toggled here and undone in a `finally`.
    """
    active_verifier = verifier if verifier is not None else OutputMatchVerifier()
    active_rng = rng if rng is not None else random.Random()
    rows, cols = _terminal_size(stdout_fd)
    diagnostics.log(f"session start: size={rows}x{cols}")

    out = os.fdopen(os.dup(stdout_fd), "w", encoding="utf-8", newline="")

    def emit(text: str) -> None:
        out.write(text.replace("\n", "\r\n"))
        out.flush()

    emit(render_banner(cols) + "\n")

    if rows < MIN_ROWS or cols < MIN_COLS:
        emit(f"This terminal is too small; {MIN_COLS}x{MIN_ROWS} is the minimum.\n")
        out.close()
        return

    if store.recovered_from is not None:
        emit("Your progress history could not be read and has been reset.\n")

    kept, excluded = partition_lessons(list(curriculum.lessons))
    notice = render_excluded_lessons(excluded)
    if notice:
        emit(notice)

    status_line = StatusLine(stream=out)
    old_termios = termios.tcgetattr(stdin_fd)
    # TCSANOW, not the default TCSAFLUSH: entering raw mode must not discard
    # input the learner already typed ahead of the prompt.
    tty.setraw(stdin_fd, termios.TCSANOW)
    plan = _shuffled_plan(kept, active_rng)
    shown_concepts: set[str] = set()
    try:
        for index, (lesson, exercise) in enumerate(plan):
            if lesson.id not in shown_concepts:
                emit(render_concept(lesson, width=cols) + "\n")
                os.read(stdin_fd, 1)
                shown_concepts.add(lesson.id)
            quit_requested = False
            try:
                record, quit_requested = _run_exercise(
                    exercise=exercise,
                    stdin_fd=stdin_fd,
                    stdout_fd=stdout_fd,
                    real_zshrc=real_zshrc,
                    verifier=active_verifier,
                    clock=clock,
                    status_line=status_line,
                    emit=emit,
                    rows=rows,
                    cols=cols,
                )
            except Exception:
                # One exercise failing to set up - a shell that never handed
                # back a handshake, say - must not take the whole session
                # down. Record it as unsolved and move on.
                diagnostics.log_exception(f"exercise {exercise.id} failed")
                emit("\nThis exercise could not be set up, so it was skipped.\n")
                record = AttemptRecord(exercise.id, "abandoned", False, 0.0, 0)
            store.record(record)
            if quit_requested:
                emit("\nLeaving the tutorial. See you next time.\n")
                break
            # Hold the verdict on screen until the learner is ready, so the
            # next exercise's shell does not immediately scroll it away. The
            # last exercise needs no wait: its verdict stays as the session
            # ends.
            if index < len(plan) - 1:
                emit("\nPress any key for the next exercise.\n")
                os.read(stdin_fd, 1)
    finally:
        diagnostics.log("session ended")
        termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_termios)
        out.flush()
        out.close()


def _terminal_size(stdout_fd: int) -> tuple[int, int]:
    try:
        size = os.get_terminal_size(stdout_fd)
    except OSError:
        return MIN_ROWS, MIN_COLS
    return size.lines, size.columns


def _run_exercise(
    *,
    exercise: Exercise,
    stdin_fd: int,
    stdout_fd: int,
    real_zshrc: Path,
    verifier: Verifier,
    clock: Callable[[], float],
    status_line: StatusLine,
    emit: Callable[[str], None],
    rows: int,
    cols: int,
) -> tuple[AttemptRecord, bool]:
    diagnostics.log(f"exercise start: {exercise.id}")
    sandbox = build_sandbox(exercise.recipe)
    progress = _ExerciseProgress()
    started = clock()

    def on_resize(new_rows: int, new_cols: int) -> None:
        diagnostics.log(f"resize: {new_rows}x{new_cols}")
        status_line.resize(new_rows, new_cols)

    try:
        status_line.reserve(rows, cols)
        try:
            status_line.paint(f"{exercise.task}    ·    hint · finish · skip · quit")
            session = PtySession(cwd=sandbox, real_zshrc=real_zshrc, stdout_fd=stdout_fd)
            try:
                start = session.start(rows=rows, cols=cols)
                diagnostics.log(f"shell started: fallback={start.used_fallback}")
                uninstall = session.install_sigwinch_forwarding(
                    source_fd=stdin_fd,
                    on_resize=on_resize,
                )
                try:
                    _drive_exercise(
                        exercise=exercise,
                        session=session,
                        stdin_fd=stdin_fd,
                        sandbox=sandbox,
                        verifier=verifier,
                        status_line=status_line,
                        emit=emit,
                        progress=progress,
                    )
                finally:
                    uninstall()
            finally:
                session.close()
        finally:
            status_line.release()
    finally:
        teardown_sandbox(sandbox)
    elapsed = clock() - started

    outcome = progress.outcome if progress.outcome is not None else SessionOutcome.ABANDONED
    first_attempt = (
        outcome is SessionOutcome.PASS and not progress.had_wrong and progress.hint_count == 0
    )
    emit(
        render_verdict(
            outcome=outcome.value,
            learner_command=progress.last_command,
            idiomatic=exercise.solution,
            width=cols,
        )
        + "\n"
    )
    record = AttemptRecord(
        exercise_id=exercise.id,
        outcome=outcome.value,
        first_attempt=first_attempt,
        elapsed=elapsed,
        hint_count=progress.hint_count,
    )
    return record, progress.quit_requested


class _ExerciseProgress:
    """Mutable per-exercise state accumulated while the shell is live."""

    def __init__(self) -> None:
        self.hint_index = 0
        self.hint_count = 0
        self.had_wrong = False
        self.solved = False
        self.last_command = ""
        self.outcome: SessionOutcome | None = None
        self.quit_requested = False


def _drive_exercise(
    *,
    exercise: Exercise,
    session: PtySession,
    stdin_fd: int,
    sandbox: Path,
    verifier: Verifier,
    status_line: StatusLine,
    emit: Callable[[str], None],
    progress: _ExerciseProgress,
) -> None:
    eof_logged = False
    while progress.outcome is None:
        ready, _, _ = select.select([stdin_fd], [], [], _POLL_TIMEOUT)
        if ready:
            data = os.read(stdin_fd, 4096)
            if data:
                if diagnostics.enabled():
                    diagnostics.log(f"input: {diagnostics.describe_input(data)}")
                session.send(data)
            elif not eof_logged:
                diagnostics.log("stdin returned EOF (closed); input can no longer arrive")
                eof_logged = True
        for report in session.poll_reports():
            _handle_report(
                report=report,
                exercise=exercise,
                sandbox=sandbox,
                verifier=verifier,
                status_line=status_line,
                emit=emit,
                progress=progress,
            )
            if progress.outcome is not None:
                break
        if progress.outcome is None:
            exit_status = session.poll_exit()
            if exit_status is not None:
                diagnostics.log(
                    f"shell exited during {exercise.id}: {diagnostics.describe_status(exit_status)}"
                )
                emit(
                    "\nThe practice shell closed. This exercise is left unsolved; "
                    "next time type finish to move on, skip to give up, or quit to leave.\n"
                )
                progress.outcome = SessionOutcome.ABANDONED


def _handle_report(
    *,
    report: CommandReport,
    exercise: Exercise,
    sandbox: Path,
    verifier: Verifier,
    status_line: StatusLine,
    emit: Callable[[str], None],
    progress: _ExerciseProgress,
) -> None:
    command = report.command.strip()

    if command == HINT:
        emit(render_hint(exercise.hints, progress.hint_index) + "\n")
        if progress.hint_index < len(exercise.hints):
            progress.hint_index += 1
            progress.hint_count += 1
        return
    if command == SKIP:
        progress.outcome = SessionOutcome.FAIL
        return
    if command == FINISH:
        progress.outcome = SessionOutcome.PASS if progress.solved else SessionOutcome.ABANDONED
        return
    if command == QUIT:
        progress.quit_requested = True
        progress.outcome = SessionOutcome.PASS if progress.solved else SessionOutcome.ABANDONED
        return

    progress.last_command = report.command
    verdict = verifier.verify(
        Attempt(report.command, cwd=relative_cwd(report.cwd, sandbox)), exercise
    )
    if verdict.outcome is VerifyOutcome.PASS:
        progress.solved = True
        status_line.paint("Solved - correct!")
        progress.outcome = SessionOutcome.PASS
    elif verdict.outcome is VerifyOutcome.FAIL:
        progress.had_wrong = True
        emit("Not matched yet - try again, or type hint, finish, skip, or quit.\n")
    else:
        emit("That command could not be verified here; try another.\n")
