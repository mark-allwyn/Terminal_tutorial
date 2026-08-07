"""The generated zshrc defines the in-shell control commands.

`hint`, `skip`, and `finish` are defined as no-op shell functions so the
learner can type them at the real prompt: they run cleanly, exit 0, and are
reported by the existing hooks like any other command, with no "command not
found" error. `finish` stands in for the natural word "done", which cannot be
used because `done` is a zsh reserved word and even parses as an error at the
prompt.
"""

from __future__ import annotations

from pathlib import Path

from terminal_teacher.shell.hooks import build_minimal_zshrc, build_wrapper_zshrc

_CONTROL_NAMES = ("hint", "skip", "finish", "quit")


def test_minimal_rc_defines_the_control_functions(tmp_path: Path) -> None:
    rc = build_minimal_zshrc(fifo_path=tmp_path / "fifo")
    for name in _CONTROL_NAMES:
        assert f"{name}()" in rc


def test_wrapper_rc_defines_the_control_functions(tmp_path: Path) -> None:
    rc = build_wrapper_zshrc(real_zshrc=tmp_path / "zshrc", fifo_path=tmp_path / "fifo")
    for name in _CONTROL_NAMES:
        assert f"{name}()" in rc
