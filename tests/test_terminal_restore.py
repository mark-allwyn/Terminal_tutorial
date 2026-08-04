"""Tests for terminal snapshot and restoration.

Every assertion goes through the public surface of `terminal_teacher.ui.terminal`
(`restore_terminal_escapes`, `TerminalGuard`), never against private helpers.

Termios restoration is exercised against a real pty obtained from
`os.openpty()`; no shell is ever spawned for those tests. The crash-path
tests (atexit, SIGTERM, SIGHUP) run a small script in a real subprocess
attached to a pty, since those routes only truly fire when a process
actually terminates. Readiness handshakes between parent and child use a
plain `os.pipe()`, never terminal output: CONTEXT.md is explicit that
terminal output must never be used for synchronisation, in the app or in
tests.
"""

from __future__ import annotations

import contextlib
import io
import os
import select
import signal
import subprocess
import sys
import termios
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from terminal_teacher.ui.terminal import TerminalGuard, restore_terminal_escapes


def _drain(master_fd: int, *, timeout: float = 0.3) -> str:
    """Read every byte currently available on `master_fd`, then stop.

    Polls with `select` rather than blocking on a fixed read size or on a
    particular expected string: this drains whatever the child already
    wrote without synchronising on its content, which is the distinction
    CONTEXT.md draws between "wait for output to stop arriving" (fine) and
    "wait for a specific string to appear" (never, even in tests).
    """
    chunks = bytearray()
    while select.select([master_fd], [], [], timeout)[0]:
        try:
            chunk = os.read(master_fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        chunks.extend(chunk)
    return chunks.decode(errors="replace")


def test_restore_terminal_escapes_emits_full_restoration_with_no_prior_snapshot() -> None:
    stream = io.StringIO()

    restore_terminal_escapes(stream)

    output = stream.getvalue()
    assert "\x1b[r" in output
    assert "\x1b[?25h" in output
    assert "\x1b[?1049l" in output


@pytest.fixture
def pty_pair() -> Iterator[tuple[int, int]]:
    master_fd, slave_fd = os.openpty()
    yield master_fd, slave_fd
    for fd in (master_fd, slave_fd):
        with contextlib.suppress(OSError):
            os.close(fd)


def test_terminal_guard_restores_termios_snapshot_on_normal_exit(
    pty_pair: tuple[int, int],
) -> None:
    _master_fd, slave_fd = pty_pair
    original = termios.tcgetattr(slave_fd)

    with TerminalGuard(fd=slave_fd, stream=io.StringIO()):
        mutated = termios.tcgetattr(slave_fd)
        mutated[3] = mutated[3] & ~termios.ECHO
        termios.tcsetattr(slave_fd, termios.TCSANOW, mutated)
        assert termios.tcgetattr(slave_fd) != original

    assert termios.tcgetattr(slave_fd) == original


_ATEXIT_SCRIPT = textwrap.dedent(
    """
    import sys

    from terminal_teacher.ui.terminal import TerminalGuard

    guard = TerminalGuard(fd=0, stream=sys.stdout)
    guard.__enter__()
    # Deliberately never call __exit__: the process ending on its own,
    # with the guard still "open", is exactly the crash path atexit
    # exists to cover.
    """
)


def test_terminal_guard_restores_via_atexit_when_process_ends_without_exit(
    tmp_path: Path, pty_pair: tuple[int, int]
) -> None:
    master_fd, slave_fd = pty_pair
    script = tmp_path / "atexit_script.py"
    script.write_text(_ATEXIT_SCRIPT)

    proc = subprocess.Popen(
        [sys.executable, str(script)],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
    )
    # Deliberately not closing our own copy of `slave_fd` before draining:
    # macOS discards buffered pty output once the last reference to the
    # slave side closes (BSD `revoke()` semantics), which would otherwise
    # race the child's exit against our read.
    try:
        assert proc.wait(timeout=10) == 0
        output = _drain(master_fd)
    finally:
        proc.kill()
        proc.wait()

    assert "\x1b[r" in output
    assert "\x1b[?25h" in output
    assert "\x1b[?1049l" in output


def test_terminal_guard_emits_restoration_escapes_on_exit(pty_pair: tuple[int, int]) -> None:
    _master_fd, slave_fd = pty_pair
    stream = io.StringIO()

    with TerminalGuard(fd=slave_fd, stream=stream):
        pass

    output = stream.getvalue()
    assert "\x1b[r" in output
    assert "\x1b[?25h" in output
    assert "\x1b[?1049l" in output


def test_terminal_guard_restore_is_idempotent(
    pty_pair: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    _master_fd, slave_fd = pty_pair
    stream = io.StringIO()
    tcsetattr_calls = []
    real_tcsetattr = termios.tcsetattr

    def spy_tcsetattr(fd: int, when: int, attrs: list[int | list[bytes | int]]) -> None:
        tcsetattr_calls.append(fd)
        real_tcsetattr(fd, when, attrs)

    monkeypatch.setattr(termios, "tcsetattr", spy_tcsetattr)

    guard = TerminalGuard(fd=slave_fd, stream=stream)
    with guard:
        pass

    # Simulate a second restoration route firing after the first already
    # ran, e.g. atexit running after a normal `with`-block exit.
    guard._restore()
    guard._restore()

    assert len(tcsetattr_calls) == 1
    assert stream.getvalue().count("\x1b[?1049l") == 1


_SIGTERM_SCRIPT = textwrap.dedent(
    """
    import os
    import signal
    import sys

    from terminal_teacher.ui.terminal import TerminalGuard

    ready_fd = int(sys.argv[1])
    with TerminalGuard(fd=0, stream=sys.stdout):
        os.write(ready_fd, b"1")
        os.close(ready_fd)
        signal.pause()
    """
)


def test_terminal_guard_restores_when_process_is_killed_with_sigterm(
    tmp_path: Path, pty_pair: tuple[int, int]
) -> None:
    master_fd, slave_fd = pty_pair
    script = tmp_path / "sigterm_script.py"
    script.write_text(_SIGTERM_SCRIPT)
    ready_r, ready_w = os.pipe()

    proc = subprocess.Popen(
        [sys.executable, str(script), str(ready_w)],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        pass_fds=(ready_w,),
    )
    os.close(ready_w)
    try:
        # Block until the child has entered the guard and is ready to be
        # killed. This is a plain pipe used purely for test orchestration,
        # never the terminal/pty stream itself, so it is not the kind of
        # output synchronisation CONTEXT.md rules out.
        assert os.read(ready_r, 1) == b"1"

        proc.terminate()
        # The chained handler re-applies SIGTERM's default disposition
        # after restoring, so the process actually dies by that signal;
        # `Popen.wait` reports that as a negative return code on POSIX.
        assert proc.wait(timeout=10) == -signal.SIGTERM

        output = _drain(master_fd)
    finally:
        os.close(ready_r)
        proc.kill()
        proc.wait()

    assert "\x1b[r" in output
    assert "\x1b[?25h" in output
    assert "\x1b[?1049l" in output


def test_terminal_guard_restores_and_chains_previous_sigterm_handler(
    pty_pair: tuple[int, int],
) -> None:
    _master_fd, slave_fd = pty_pair
    original = termios.tcgetattr(slave_fd)
    previous_calls: list[int] = []

    def previous_handler(signum: int, frame: object) -> None:
        previous_calls.append(signum)

    old_handler = signal.signal(signal.SIGTERM, previous_handler)
    try:
        stream = io.StringIO()
        with TerminalGuard(fd=slave_fd, stream=stream):
            mutated = termios.tcgetattr(slave_fd)
            mutated[3] = mutated[3] & ~termios.ECHO
            termios.tcsetattr(slave_fd, termios.TCSANOW, mutated)

            os.kill(os.getpid(), signal.SIGTERM)

            assert termios.tcgetattr(slave_fd) == original
            assert "\x1b[?1049l" in stream.getvalue()
            assert previous_calls == [signal.SIGTERM]
    finally:
        signal.signal(signal.SIGTERM, old_handler)


def test_terminal_guard_restores_on_sighup(pty_pair: tuple[int, int]) -> None:
    _master_fd, slave_fd = pty_pair
    original = termios.tcgetattr(slave_fd)

    old_handler = signal.signal(signal.SIGHUP, lambda signum, frame: None)
    try:
        stream = io.StringIO()
        with TerminalGuard(fd=slave_fd, stream=stream):
            mutated = termios.tcgetattr(slave_fd)
            mutated[3] = mutated[3] & ~termios.ECHO
            termios.tcsetattr(slave_fd, termios.TCSANOW, mutated)

            os.kill(os.getpid(), signal.SIGHUP)

            assert termios.tcgetattr(slave_fd) == original
            assert "\x1b[?1049l" in stream.getvalue()
    finally:
        signal.signal(signal.SIGHUP, old_handler)


def test_terminal_guard_restores_termios_snapshot_on_exception_path(
    pty_pair: tuple[int, int],
) -> None:
    _master_fd, slave_fd = pty_pair
    original = termios.tcgetattr(slave_fd)

    class DeliberateFailure(Exception):
        pass

    with (
        pytest.raises(DeliberateFailure),
        TerminalGuard(fd=slave_fd, stream=io.StringIO()),
    ):
        mutated = termios.tcgetattr(slave_fd)
        mutated[3] = mutated[3] & ~termios.ECHO
        termios.tcsetattr(slave_fd, termios.TCSANOW, mutated)
        raise DeliberateFailure("caller broke mid-session")

    assert termios.tcgetattr(slave_fd) == original
