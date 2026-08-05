"""The single context manager that owns every terminal mutation the app makes.

`TerminalGuard` snapshots the controlling terminal's `termios` settings on
entry and restores them, alongside a blind reset of the escape-sequence
state the app might have changed, on exit. Restoration is idempotent and
does not depend on knowing precisely what was changed: it always emits a
full-window scroll region, shows the cursor, and leaves the alternate
screen, whether or not any of the three was ever set. It is wired to fire
exactly once no matter which of normal exit, an exception propagating out
of the `with` block, `atexit`, or `SIGTERM`/`SIGHUP` triggers it.

`restore_terminal_escapes` is the standalone half of that: only the escape
sequences, callable with no snapshot and no prior `TerminalGuard` entry at
all, for a future `--repair` flag that has to work even when the app never
initialised.
"""

from __future__ import annotations

import atexit
import os
import signal
import sys
import termios
from collections.abc import Callable
from types import FrameType, TracebackType
from typing import TextIO

#: Reset the scroll region to the full window, show the cursor, and leave
#: the alternate screen. Unconditional: safe to emit even when none of the
#: three was ever set, which is what makes restoration idempotent.
_RESTORE_ESCAPES = "\x1b[r\x1b[?25h\x1b[?1049l"

#: Signals that must not leave the terminal in a mutated state if they end
#: the process instead of the normal `with`-block exit. `SIGTERM` is the
#: standard polite-termination signal; `SIGHUP` fires when the controlling
#: terminal itself closes (e.g. the window is closed mid-session).
_CHAINED_SIGNALS = (signal.SIGTERM, signal.SIGHUP)

_SignalHandler = Callable[[int, FrameType | None], object] | int | signal.Handlers | None


def restore_terminal_escapes(stream: TextIO = sys.stdout) -> None:
    """Write only the restoration escape sequences; no termios involved.

    Safe to call with no prior snapshot and no matching `TerminalGuard`
    entry, which is what lets a `--repair` flag recover a terminal left in
    a bad state by a previous run that crashed hard enough to skip every
    other restoration route.
    """
    stream.write(_RESTORE_ESCAPES)
    stream.flush()


class TerminalGuard:
    """Context manager owning every terminal mutation the app makes.

    Snapshots the controlling terminal's `termios` settings on entry.
    `__exit__` restores them, alongside the escape sequences from
    `restore_terminal_escapes`, on both a normal `with`-block exit and an
    exception propagating out of it: a `with`-statement calls `__exit__`
    on either route, so both are covered by the same restore call.
    Restoration only ever touches the terminal once: a `_restored` flag
    makes every route beyond the first a no-op, which matters once
    `atexit` and signal handlers are wired to the same restore call and
    more than one of them can fire for a single process exit.

    Entry also installs handlers for `SIGTERM` and `SIGHUP` and registers
    an `atexit` callback, so restoration still happens if the process is
    killed or crashes instead of leaving the `with` block normally.
    Whatever `SIGTERM`/`SIGHUP` handler was installed before is chained,
    not discarded: this class's handler restores the terminal first, then
    invokes the previous handler (or, if none was installed, re-applies
    the signal's default disposition), so installing this guard never
    silently swallows another part of the process's signal handling.
    """

    def __init__(self, *, fd: int, stream: TextIO = sys.stdout) -> None:
        self._fd = fd
        self._stream = stream
        self._snapshot: list[int | list[bytes | int]] | None = None
        self._restored = False
        self._previous_handlers: dict[signal.Signals, _SignalHandler] = {}

    def __enter__(self) -> TerminalGuard:
        self._snapshot = termios.tcgetattr(self._fd)
        atexit.register(self._restore)
        for sig in _CHAINED_SIGNALS:
            self._previous_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, self._handle_signal)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._restore()

    def _handle_signal(self, signum: int, frame: FrameType | None) -> None:
        self._restore()
        previous = self._previous_handlers.get(signal.Signals(signum))
        if callable(previous):
            previous(signum, frame)
        elif previous == signal.SIG_DFL:
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)
        # SIG_IGN, or nothing recorded: nothing further to do.

    def _restore(self) -> None:
        if self._restored:
            return
        self._restored = True
        restore_terminal_escapes(self._stream)
        if self._snapshot is not None:
            termios.tcsetattr(self._fd, termios.TCSANOW, self._snapshot)
