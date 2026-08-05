"""The `terminal-teacher` entry point.

Parses arguments, and either repairs a terminal left in a bad state by an
earlier crashed run and exits, or opens the progress store, loads the shipped
curriculum, and drives a session under `TerminalGuard` so the terminal is
restored no matter how the session ends.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from terminal_teacher.curriculum.loader import load_curriculum
from terminal_teacher.progress import ProgressStore
from terminal_teacher.session import run_session
from terminal_teacher.ui import TerminalGuard, restore_terminal_escapes

#: The shipped curriculum root, holding `lessons/` and `recipes/`.
_CURRICULUM_ROOT = Path(__file__).resolve().parent / "curriculum"

#: Default location of the learner's progress database.
_DEFAULT_DB = Path.home() / ".terminal-teacher" / "progress.db"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="terminal-teacher",
        description="Practise finding things at the command line.",
    )
    parser.add_argument(
        "--repair",
        action="store_true",
        help="restore a terminal left in a bad state by a crashed run, then exit",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=_DEFAULT_DB,
        help="path to the progress database",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI. Returns the process exit code."""
    args = _parse_args(argv)

    if args.repair:
        restore_terminal_escapes()
        return 0

    args.db.parent.mkdir(parents=True, exist_ok=True)
    store = ProgressStore.open(args.db)
    try:
        curriculum = load_curriculum(_CURRICULUM_ROOT)
        stdin_fd, stdout_fd = sys.stdin.fileno(), sys.stdout.fileno()
        with TerminalGuard(fd=stdin_fd):
            run_session(
                curriculum=curriculum,
                store=store,
                stdin_fd=stdin_fd,
                stdout_fd=stdout_fd,
                real_zshrc=Path.home() / ".zshrc",
            )
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
