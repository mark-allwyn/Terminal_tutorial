"""Opt-in diagnostic logging, for debugging session issues on a real terminal.

Writes timestamped event lines to the file named by the `TERMINAL_TEACHER_DEBUG`
environment variable, and does nothing at all when that variable is unset. It
records only app events - terminal size, exercise ids, input timing and shape,
shell exit status, and exceptions - and never the learner's keystroke *content*
or their environment, so a shared log cannot leak a password typed at the
prompt or a key exported in `.zshrc`.
"""

from __future__ import annotations

import os
import time
import traceback

_PATH = os.environ.get("TERMINAL_TEACHER_DEBUG")


def enabled() -> bool:
    """True when diagnostic logging is turned on for this run."""
    return bool(_PATH)


def log(message: str) -> None:
    """Append one timestamped event line, if logging is enabled."""
    if not _PATH:
        return
    try:
        with open(_PATH, "a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%H:%M:%S')} {message}\n")
    except OSError:
        pass


def log_exception(context: str) -> None:
    """Record the current exception under `context`, if logging is enabled."""
    if not _PATH:
        return
    log(f"{context}: EXCEPTION\n{traceback.format_exc().rstrip()}")


def describe_input(data: bytes) -> str:
    """Summarise a chunk of input without recording its content.

    Reports the byte count and any control bytes present (as hex), so a log
    can show that, say, an EOT (0x04) or a focus-report escape arrived just
    before the shell exited, without ever capturing what the learner typed.
    """
    controls = sorted({b for b in data if b < 0x20 or b == 0x7F})
    control_hex = " ".join(f"0x{b:02x}" for b in controls)
    return f"{len(data)} bytes; control=[{control_hex}]"


def describe_status(status: int) -> str:
    """Describe a raw `waitpid` status as exited-with-code or killed-by-signal."""
    if os.WIFEXITED(status):
        return f"exited code={os.WEXITSTATUS(status)}"
    if os.WIFSIGNALED(status):
        return f"killed signal={os.WTERMSIG(status)}"
    return f"raw={status}"
