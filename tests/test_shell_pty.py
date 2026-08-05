"""Tests for the PTY byte proxy and the FIFO hook-report side channel.

Every synchronisation point in these tests is a hook record arriving over
the FIFO (or, for resize, a direct kernel ioctl readback) - never terminal
output. CONTEXT.md is explicit that matching on a prompt string is flaky
because Powerlevel10k rewrites the prompt, and the spike in the scratchpad
proved waiting on the side channel is what makes the equivalent checks pass
reliably. PTY-spawning tests here run only against the generated minimal
zshrc (`terminal_teacher.shell.hooks.build_minimal_zshrc`), never the
developer's real `~/.zshrc`, so they do not depend on whose machine they
run on.

Where a test spawns a child under a pty and then reads, the parent keeps
its own copy of the slave fd open until after the final drain: on macOS,
buffered slave-side output is discarded once the last fd referencing the
slave closes, which would otherwise race the child's exit against the
read. See `tests/test_terminal_restore.py` for the same note from pass 1.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from terminal_teacher.shell.errors import HooksNeverFiredError
from terminal_teacher.shell.hooks import (
    CommandReport,
    Handshake,
    HookChannel,
    build_minimal_zshrc,
    build_wrapper_zshrc,
    create_fifo,
    parse_record,
)
from terminal_teacher.shell.pty_session import PtySession
from terminal_teacher.ui.errors import TerminalTooSmallError
from terminal_teacher.ui.statusline import MIN_COLS, MIN_ROWS

#: Deadline budget for any single wait-for-a-record poll loop in this file.
#: Generous enough that a slow CI machine never flakes, small enough that a
#: genuine deadlock is reported back quickly rather than hanging the suite.
_WAIT_TIMEOUT = 10.0


def _wait_for_records(
    channel: HookChannel, *, minimum: int, timeout: float = _WAIT_TIMEOUT
) -> list[Handshake | CommandReport]:
    """Poll `channel` until at least `minimum` records have arrived in total.

    Never sleeps as the synchronisation itself: the condition checked each
    iteration is real record arrival over the FIFO side channel, bounded by
    an explicit deadline, exactly the pattern CONTEXT.md and the spike use.
    """
    deadline = time.monotonic() + timeout
    collected: list[Handshake | CommandReport] = []
    while time.monotonic() < deadline:
        collected.extend(channel.poll())
        if len(collected) >= minimum:
            return collected
        time.sleep(0.02)
    return collected


def test_parse_record_reads_handshake_line() -> None:
    record = parse_record("HANDSHAKE|5.9")

    assert record == Handshake(zsh_version="5.9")


def test_parse_record_reads_report_line() -> None:
    record = parse_record("REPORT|0|/tmp/sandbox|find . -name '*.log'")

    assert record == CommandReport(command="find . -name '*.log'", exit_code=0, cwd="/tmp/sandbox")


def test_parse_record_decodes_escaped_newline_in_command_text() -> None:
    record = parse_record(r"REPORT|1|/tmp|echo one\necho two")

    assert record == CommandReport(command="echo one\necho two", exit_code=1, cwd="/tmp")


def test_parse_record_returns_none_for_unrecognised_line() -> None:
    assert parse_record("garbage that matches no known record prefix") is None


def test_minimal_zshrc_references_the_given_fifo_path() -> None:
    fifo = Path("/tmp/tt-fifo-example")

    zshrc = build_minimal_zshrc(fifo_path=fifo)

    assert str(fifo) in zshrc


def test_minimal_zshrc_installs_hooks_with_add_zsh_hook() -> None:
    zshrc = build_minimal_zshrc(fifo_path=Path("/tmp/tt-fifo-example"))

    assert "add-zsh-hook preexec" in zshrc
    assert "add-zsh-hook precmd" in zshrc


def test_wrapper_zshrc_sources_real_config_before_installing_hooks() -> None:
    real_zshrc = Path("/tmp/example-home/.zshrc")

    zshrc = build_wrapper_zshrc(real_zshrc=real_zshrc, fifo_path=Path("/tmp/tt-fifo-example"))

    source_index = zshrc.index("source")
    hook_index = zshrc.index("add-zsh-hook preexec")
    assert source_index < hook_index


def test_wrapper_zshrc_guards_the_source_with_a_readability_check_not_its_exit_code() -> None:
    real_zshrc = Path("/tmp/example-home/.zshrc")

    zshrc = build_wrapper_zshrc(real_zshrc=real_zshrc, fifo_path=Path("/tmp/tt-fifo-example"))

    # Guarded by readability so a missing file is skipped, but the source's
    # own exit code is not treated as failure: a working .zshrc whose last
    # command returns non-zero must not trigger a spurious warning.
    assert "[[ -r" in zshrc
    assert "source" in zshrc
    assert "could not load your zshrc" not in zshrc


def test_hook_channel_receives_a_record_written_by_another_process() -> None:
    fifo_path = create_fifo()
    channel = HookChannel(fifo_path)
    try:
        writer_fd = os.open(str(fifo_path), os.O_WRONLY)
        try:
            os.write(writer_fd, b"HANDSHAKE|5.9\n")
        finally:
            os.close(writer_fd)

        records = _wait_for_records(channel, minimum=1)
    finally:
        channel.close()

    assert records == [Handshake(zsh_version="5.9")]


def test_hook_channel_open_never_blocks_with_no_writer_present() -> None:
    fifo_path = create_fifo()

    # If opening the read end blocked waiting for a writer, this call would
    # hang forever, since nothing ever opens the FIFO for writing in this
    # test. A bounded pytest run timing out is the failure signature; the
    # assertion below is just confirming we got here at all.
    channel = HookChannel(fifo_path)
    try:
        assert channel.poll() == []
    finally:
        channel.close()


def test_pty_session_start_refuses_terminal_below_minimum_rows(tmp_path: Path) -> None:
    session = PtySession(cwd=tmp_path)

    with pytest.raises(TerminalTooSmallError):
        session.start(rows=MIN_ROWS - 1, cols=MIN_COLS)


def test_pty_session_start_refuses_terminal_below_minimum_cols(tmp_path: Path) -> None:
    session = PtySession(cwd=tmp_path)

    with pytest.raises(TerminalTooSmallError):
        session.start(rows=MIN_ROWS, cols=MIN_COLS - 1)


def _wait_for_reports(
    session: PtySession, *, minimum: int, timeout: float = _WAIT_TIMEOUT
) -> list[CommandReport]:
    """Poll `session.poll_reports()` until at least `minimum` reports arrived.

    The same bounded-poll-on-the-side-channel pattern as `_wait_for_records`,
    applied to the higher-level `PtySession` API instead of a raw
    `HookChannel`.
    """
    deadline = time.monotonic() + timeout
    collected: list[CommandReport] = []
    while time.monotonic() < deadline:
        collected.extend(session.poll_reports())
        if len(collected) >= minimum:
            return collected
        time.sleep(0.02)
    return collected


@pytest.fixture
def harmless_real_zshrc(tmp_path: Path) -> Path:
    """A `real_zshrc` fixture that sources cleanly and instantly.

    Stands in for "the learner's config worked fine" without ever touching
    the developer's actual `~/.zshrc`, so the happy-path test does not
    depend on whose machine it runs on.
    """
    fixture = tmp_path / "harmless.zshrc"
    fixture.write_text("typeset -g TT_FIXTURE_LOADED=1\n")
    return fixture


@pytest.fixture
def hanging_real_zshrc(tmp_path: Path) -> Path:
    """A `real_zshrc` fixture that never finishes sourcing.

    Stands in for "the learner's config is broken badly enough to hang",
    the one case the wrapper's readability-guarded source cannot help
    with, since the source call never returns control at all. Used to
    exercise the fallback path deterministically, without ever touching
    the developer's actual `~/.zshrc`.
    """
    fixture = tmp_path / "hanging.zshrc"
    fixture.write_text("read -r _tt_never_arrives\n")
    return fixture


def test_pty_session_start_succeeds_without_fallback_when_real_config_is_fine(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc)
    try:
        result = session.start(rows=24, cols=80)
    finally:
        session.close()

    assert result.used_fallback is False
    assert result.handshake.zsh_version


def test_pty_session_start_falls_back_when_real_config_hangs(
    tmp_path: Path, hanging_real_zshrc: Path
) -> None:
    session = PtySession(
        cwd=tmp_path,
        real_zshrc=hanging_real_zshrc,
        handshake_timeout=1.5,
        fallback_timeout=10.0,
    )
    try:
        result = session.start(rows=24, cols=80)
    finally:
        session.close()

    assert result.used_fallback is True
    assert result.handshake.zsh_version


def test_pty_session_start_refuses_when_hooks_never_fire_even_on_fallback(
    tmp_path: Path, hanging_real_zshrc: Path
) -> None:
    # A shell binary that exits instantly and never runs any zsh hook code
    # at all: neither attempt can ever produce a handshake, regardless of
    # zshrc content, which is exactly the "hooks never fire even on the
    # fallback" case `start` must refuse rather than silently proceed.
    session = PtySession(
        cwd=tmp_path,
        shell="/usr/bin/true",
        real_zshrc=hanging_real_zshrc,
        handshake_timeout=1.0,
        fallback_timeout=1.0,
    )
    try:
        with pytest.raises(HooksNeverFiredError):
            session.start(rows=24, cols=80)
    finally:
        session.close()


def test_pty_session_continuous_drain_prevents_deadlock_on_large_output(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    # Discarding the forwarded bytes entirely: the ADR under test is that
    # the pty is drained continuously regardless of whether anything
    # downstream is consuming the output, not that a fast consumer happens
    # to keep up.
    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    try:
        session.start(rows=24, cols=100)

        # Far more output than the kernel's pty buffer can hold unread:
        # if the drain ever stops, the shell's own `echo` blocks on write()
        # partway through and precmd - hence this report - never fires.
        session.send(
            b"for i in $(seq 1 6000); do "
            b'echo "filler line $i padded with extra text to fill the pty buffer faster"; '
            b"done\n"
        )

        reports = _wait_for_reports(session, minimum=1, timeout=20.0)
    finally:
        session.close()
        os.close(devnull)

    assert any("seq 1 6000" in report.command for report in reports)
    assert all(report.exit_code == 0 for report in reports if "seq 1 6000" in report.command)


def test_hook_write_with_no_reader_ever_present_does_not_block_the_shell(
    tmp_path: Path,
) -> None:
    # The FIFO is created but nothing ever opens it for reading - the "dead
    # reader" case the hook writer must survive without blocking. Sourcing
    # the generated zshrc itself triggers a handshake write attempt at the
    # bottom of the script, so this exercises the real writer, not a copy
    # of it.
    fifo_path = create_fifo()
    zshrc = build_minimal_zshrc(fifo_path=fifo_path)
    zshrc_file = tmp_path / ".zshrc"
    zshrc_file.write_text(zshrc)

    # `subprocess.run`'s own timeout is the safety net: if the write ever
    # blocked, this call would hang past it and raise, rather than the
    # test process itself wedging the way a real dead-reader bug would
    # wedge the learner's shell.
    result = subprocess.run(
        ["/bin/zsh", "-f", "-c", f"source {zshrc_file}; print -r -- DONE_$?"],
        capture_output=True,
        text=True,
        timeout=5,
    )

    assert "DONE_0" in result.stdout


def _read_pty_winsize(fd: int) -> tuple[int, int]:
    import fcntl
    import struct
    import termios

    packed = fcntl.ioctl(fd, termios.TIOCGWINSZ, struct.pack("HHHH", 0, 0, 0, 0))
    rows, cols, _, _ = struct.unpack("HHHH", packed)
    return rows, cols


def test_pty_session_resize_updates_the_ptys_kernel_window_size(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    try:
        session.start(rows=24, cols=80)

        session.resize(30, 120)

        # Read the kernel's own record of the pty's window size back via
        # ioctl - a synchronous, deterministic check, not a race against
        # anything the child shell does with it.
        master_fd = session._master_fd
        assert master_fd is not None
        assert _read_pty_winsize(master_fd) == (30, 120)
        assert session.size == (30, 120)
    finally:
        session.close()
        os.close(devnull)


def test_pty_session_resize_refuses_size_below_minimum(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    try:
        session.start(rows=24, cols=80)

        with pytest.raises(TerminalTooSmallError):
            session.resize(MIN_ROWS - 1, MIN_COLS)

        assert session.size == (24, 80)
    finally:
        session.close()
        os.close(devnull)


def _wait_for_child_process(pid: int, *, name: str, timeout: float = _WAIT_TIMEOUT) -> None:
    """Poll for a process named `name` under `pid` using `pgrep`.

    A real OS-level check, bounded by an explicit deadline: not terminal
    output, not a blind sleep. Used to know a long-running command has
    actually started before sending Ctrl+C, so the interrupt cannot land
    too early and merely abort line editing instead of the command itself.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(["pgrep", "-P", str(pid), name], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            return
        time.sleep(0.02)
    raise AssertionError(f"no {name!r} child of pid {pid} appeared within {timeout}s")


def test_ctrl_c_reaches_the_child_shell_and_interrupts_the_running_command(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    try:
        session.start(rows=24, cols=100)
        session.send(b"sleep 30\n")

        pid = session._pid
        assert pid is not None
        _wait_for_child_process(pid, name="sleep", timeout=10.0)

        # Ctrl+C, sent verbatim through `send` exactly like any other
        # keystroke: nothing in this module special-cases it.
        session.send(b"\x03")

        reports = _wait_for_reports(session, minimum=1, timeout=10.0)
    finally:
        session.close()
        os.close(devnull)

    sleep_reports = [report for report in reports if report.command == "sleep 30"]
    assert sleep_reports, f"no report for 'sleep 30' among {reports}"
    # A command killed by SIGINT reports a non-zero exit code; the shell
    # would report 0 if it had run to completion instead of being
    # interrupted, which is exactly the behaviour this test rules out.
    assert sleep_reports[0].exit_code != 0


def test_child_environment_is_never_written_to_any_generated_file(
    tmp_path: Path, harmless_real_zshrc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A stand-in for the live API key CONTEXT.md warns the learner's real
    # .zshrc exports: if it ever leaked into a generated file, this is
    # exactly the string that would appear.
    secret = "tt-fake-secret-should-never-be-written-anywhere-9f3ac21"
    monkeypatch.setenv("TT_FAKE_API_KEY", secret)

    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    try:
        session.start(rows=24, cols=80)
        session.send(b"echo hi\n")
        _wait_for_reports(session, minimum=1, timeout=10.0)

        for directory in session._temp_dirs:
            for path in directory.rglob("*"):
                if path.is_file():
                    assert secret not in path.read_bytes().decode(errors="replace")
    finally:
        session.close()
        os.close(devnull)


def test_child_environment_is_never_written_when_fallback_zshrc_is_used(
    tmp_path: Path, hanging_real_zshrc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The happy-path leak test above only ever exercises
    # `build_wrapper_zshrc`, since its real config sources cleanly on the
    # first attempt. This one forces the fallback so `build_minimal_zshrc`
    # - the other generated-zshrc shape, and the one the fallback path is
    # exactly the case where things are already going wrong - gets the
    # same scan.
    secret = "tt-fake-secret-should-never-be-written-anywhere-fallback-7b1"
    monkeypatch.setenv("TT_FAKE_API_KEY", secret)

    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(
        cwd=tmp_path,
        real_zshrc=hanging_real_zshrc,
        handshake_timeout=1.5,
        fallback_timeout=10.0,
        stdout_fd=devnull,
    )
    try:
        result = session.start(rows=24, cols=80)
        assert result.used_fallback is True

        for directory in session._temp_dirs:
            for path in directory.rglob("*"):
                if path.is_file():
                    assert secret not in path.read_bytes().decode(errors="replace")
    finally:
        session.close()
        os.close(devnull)


def test_close_completes_within_a_bounded_timeout_even_if_the_drain_is_disabled(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    # `_disable_drain_for_tests` is the private seam documented on
    # `PtySession.__init__`: it exists solely to let this test reproduce a
    # continuous-drain regression without needing a second, separate way to
    # break the thread. With the drain off, the big loop below fills the
    # pty's kernel buffer and the child blocks on write() almost
    # immediately - exactly the "stuck child" case `close()` must still
    # recover from in bounded time.
    devnull = os.open(os.devnull, os.O_WRONLY)
    terminate_timeout = 2.0
    session = PtySession(
        cwd=tmp_path,
        real_zshrc=harmless_real_zshrc,
        stdout_fd=devnull,
        terminate_timeout=terminate_timeout,
        _disable_drain_for_tests=True,
    )
    try:
        session.start(rows=24, cols=100)
        session.send(
            b"for i in $(seq 1 6000); do "
            b'echo "filler line $i padded with extra text to fill the pty buffer faster"; '
            b"done\n"
        )
        # Not a stand-in for synchronising on anything the assertion below
        # checks: it only gives the loop a moment to actually start
        # producing output before `close()` is timed, so the child is
        # already stuck on write() by the time teardown begins. The
        # assertion itself is a hard wall-clock bound measured with
        # `time.monotonic()`, not a race against this pause's length.
        time.sleep(0.5)

        start = time.monotonic()
        session.close()
        elapsed = time.monotonic() - start
    finally:
        os.close(devnull)

    # Generous margin over `terminate_timeout` itself: enough to absorb
    # scheduling noise on a slow CI machine without masking a regression
    # back to the unbounded wait this test exists to catch.
    assert elapsed < terminate_timeout + 2.0


def _wait_for_no_matching_process(pattern: str, *, timeout: float = _WAIT_TIMEOUT) -> None:
    """Poll `pgrep -f pattern` until it reports no matches, bounded by a deadline.

    A real OS-level check, not terminal output and not a blind sleep: the
    condition polled each iteration is the process table itself.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
        if not result.stdout.strip():
            return
        time.sleep(0.02)
    raise AssertionError(f"a process matching {pattern!r} still exists after {timeout}s")


def test_close_kills_backgrounded_jobs_including_reparented_ones(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    # zsh job control puts every job in its own process group, separate
    # from the shell's own, so killing only the shell's group (the
    # original bug) leaves an ordinary backgrounded command running as an
    # orphan. A job started inside a subshell that then exits -
    # `(sleep N &)` - is the harder case: once the subshell is gone, the
    # job is not even a descendant of the shell any more, only a member of
    # the same session, which is exactly why teardown has to walk session
    # membership rather than the parent tree. Distinctive, unlikely-
    # elsewhere numbers (not the 400-series used in earlier probes) so
    # pgrep cannot match a stale process left over from a previous run.
    ordinary_marker = "sleep 271828"
    reparented_marker = "sleep 271829"
    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    try:
        session.start(rows=24, cols=100)
        session.send(f"{ordinary_marker} &\n".encode())
        session.send(f"({reparented_marker} &) ; echo done\n".encode())
        _wait_for_reports(session, minimum=2, timeout=10.0)

        for marker in (ordinary_marker, reparented_marker):
            started = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
            assert started.stdout.split(), f"{marker!r} never started"

        session.close()

        _wait_for_no_matching_process(ordinary_marker, timeout=10.0)
        _wait_for_no_matching_process(reparented_marker, timeout=10.0)
    finally:
        os.close(devnull)
        # Belt and braces, for both shapes: if either assertion above ever
        # fails, this test must not itself be the reason a long-lived
        # `sleep` is left running on the machine.
        for marker in (ordinary_marker, reparented_marker):
            leftover = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
            for token in leftover.stdout.split():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(int(token), signal.SIGKILL)
        # Belt and braces: if the assertion above ever fails, this test
        # must not itself be the reason a long-lived `sleep` is left
        # running on the machine.
        leftover = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True)
        for token in leftover.stdout.split():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(token), signal.SIGKILL)


def _set_pty_winsize_for_test(fd: int, rows: int, cols: int) -> None:
    import fcntl
    import struct
    import termios

    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def test_install_sigwinch_forwarding_forwards_a_real_sigwinch_to_the_child(
    tmp_path: Path, harmless_real_zshrc: Path
) -> None:
    devnull = os.open(os.devnull, os.O_WRONLY)
    session = PtySession(cwd=tmp_path, real_zshrc=harmless_real_zshrc, stdout_fd=devnull)
    # A stand-in for the real controlling terminal: a second pty this test
    # owns, so its size can be set deterministically before delivering
    # SIGWINCH, without depending on whatever real terminal (if any) is
    # attached to the test process's own stdin.
    source_master_fd, source_slave_fd = os.openpty()
    uninstall = None
    try:
        session.start(rows=24, cols=80)

        on_resize_calls: list[tuple[int, int]] = []
        uninstall = session.install_sigwinch_forwarding(
            source_fd=source_slave_fd,
            on_resize=lambda rows, cols: on_resize_calls.append((rows, cols)),
        )

        _set_pty_winsize_for_test(source_slave_fd, 40, 130)
        os.kill(os.getpid(), signal.SIGWINCH)

        # Signal delivery is asynchronous: the interpreter only notices a
        # pending signal between bytecode instructions. Poll for the
        # callback's side effect against a deadline rather than assuming
        # it has already run by the next line.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not on_resize_calls:
            time.sleep(0.01)

        # Reusing the session's own hook-write function as a one-off
        # command is what lets "the child sees the new size" be checked
        # over the FIFO side channel rather than by reading terminal
        # output: it is the same mechanism `precmd`/`preexec` already use,
        # just invoked directly instead of from those hooks.
        session.send(b'_tt_write_record "REPORT|0|$PWD|SIZE_CHECK:$LINES:$COLUMNS"\n')
        reports = _wait_for_reports(session, minimum=1, timeout=10.0)
    finally:
        if uninstall is not None:
            uninstall()
        session.close()
        os.close(source_master_fd)
        os.close(source_slave_fd)
        os.close(devnull)

    assert on_resize_calls == [(40, 130)]
    assert session.size == (40, 130)
    size_reports = [r for r in reports if r.command.startswith("SIZE_CHECK:")]
    assert size_reports, f"no SIZE_CHECK report among {reports}"
    assert size_reports[0].command == "SIZE_CHECK:40:130"


def test_start_refuses_too_small_terminal_with_a_shell_specific_message(
    tmp_path: Path,
) -> None:
    session = PtySession(cwd=tmp_path)

    with pytest.raises(TerminalTooSmallError) as excinfo:
        session.start(rows=MIN_ROWS - 1, cols=MIN_COLS)

    message = str(excinfo.value)
    assert "shell session" in message
    assert "status line" not in message
