"""Hosts the learner's real zsh in a PTY and proxies bytes to and from it.

`PtySession` spawns the shell attached to a pty, waits for the handshake
hook record before trusting the session at all, and falls back once to the
minimal zshrc if the learner's own config never produces one. A background
thread drains the pty continuously for the entire life of the session: this
is the load-bearing ADR in `CONTEXT.md` - Powerlevel10k emits a great deal
per prompt, and once the pty's kernel buffer fills, the child's own write()
blocks and the shell stops making progress entirely, hooks included. A proxy
that only reads when it wants data deadlocks the shell; this one never
stops reading for as long as the session is alive, independent of whether
anything downstream is currently consuming the bytes.

`SIGWINCH` handling and the `resize`/`send` primitives forward the terminal
size and raw input bytes - Ctrl+C's `0x03` included - to the child verbatim
and unexamined: the child's own pty slave termios decides what a byte means,
which is what lets Ctrl+C reach the shell rather than this process.

Nothing here ever reads, prints, or writes the child's environment to a log
or a file: `os.environ` is copied once, in memory, only to hand the child
its normal environment via `execvpe`, exactly as any process launcher must.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import select
import shutil
import signal
import struct
import subprocess
import termios
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from terminal_teacher.shell.errors import (
    HooksNeverFiredError,
    SessionNotStartedError,
    ShellTerminalTooSmallError,
)
from terminal_teacher.shell.hooks import (
    CommandReport,
    Handshake,
    HookChannel,
    build_minimal_zshrc,
    build_wrapper_zshrc,
    create_fifo,
    write_zdotdir,
)
from terminal_teacher.ui.errors import TerminalTooSmallError
from terminal_teacher.ui.statusline import MIN_COLS, MIN_ROWS

#: How long to wait for the handshake against the learner's own config
#: before falling back to the minimal zshrc.
DEFAULT_HANDSHAKE_TIMEOUT = 5.0

#: How long to wait for the handshake against the minimal fallback before
#: refusing to start altogether. If hooks do not fire even here, nothing
#: about the session can be graded, so it must not start silently.
DEFAULT_FALLBACK_TIMEOUT = 5.0

#: `select` timeout used while polling the pty master for the continuous
#: drain and the input-forwarding loop. Short enough that a `stop` request
#: or a closed child is noticed promptly, without busy-looping.
_POLL_TIMEOUT = 0.05

_DRAIN_CHUNK_SIZE = 65536
_HANDSHAKE_POLL_INTERVAL = 0.02

#: Bound on how long teardown waits for a killed child to actually be
#: reaped. A child stuck mid-write to a full, undrained pty can otherwise
#: leave `waitpid` blocked indefinitely - see `PtySession._kill_and_wait`.
#: Keeping this finite is what lets `close()` stay "safe to call from a
#: `finally` block regardless of what happened during use" even when the
#: drain itself is what is broken.
DEFAULT_TERMINATE_TIMEOUT = 5.0
_TERMINATE_POLL_INTERVAL = 0.05

#: How long to wait after the graceful `SIGTERM` before escalating to
#: `SIGKILL`. Short: zsh has nothing meaningful to clean up on exit, so
#: this only needs to be long enough for a signal already in flight to
#: land, not a real graceful-shutdown wait.
_GRACEFUL_SIGNAL_GRACE_PERIOD = 0.2


@dataclass(frozen=True)
class SessionStart:
    """Result of `PtySession.start`.

    `used_fallback` is True when the learner's own config failed to
    produce a handshake in time and the minimal zshrc was used instead:
    the caller needs this to tell the learner why their prompt, plugins,
    or keybindings look unfamiliar for this session.
    """

    used_fallback: bool
    handshake: Handshake


def _set_winsize(fd: int, rows: int, cols: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def _get_winsize(fd: int) -> tuple[int, int]:
    packed = fcntl.ioctl(fd, termios.TIOCGWINSZ, struct.pack("HHHH", 0, 0, 0, 0))
    rows, cols, _, _ = struct.unpack("HHHH", packed)
    return rows, cols


def _session_process_groups(pid: int) -> set[int]:
    """Every process group belonging to `pid`'s session.

    `os.login_tty` makes the shell a session leader, so every process it
    starts inherits its session id - including a backgrounded job that
    later gets re-parented to `init`/`launchd` once whatever spawned it
    (e.g. a subshell run as `(sleep 90 &)`) exits. Walking descendants via
    `pgrep -P` misses exactly that case: once the intermediate parent is
    gone, the job is no longer anyone's descendant, but it is still a
    member of the same session, and session membership survives
    re-parenting. That is also the semantically correct boundary: a
    process that deliberately calls `setsid()` leaves the session and
    should survive teardown, which mirrors how a real terminal hangup
    behaves.

    macOS has no `pgrep -s` for "processes in this session" and no
    `/proc` to read session ids from directly, so this lists every pid on
    the system with `ps` and calls `os.getsid` on each, keeping only the
    ones that match. `os.getsid`/`os.getpgid` on another user's process,
    or on one that has already exited since `ps` listed it, raise
    `PermissionError`/`ProcessLookupError` respectively; either is just
    skipped rather than aborting the whole sweep over one uninteresting
    pid. If `pid` itself is already gone by the time this is called - the
    escalation re-scan in `_kill_and_wait` calls this a second time, after
    a `SIGTERM` that might already have finished the shell off - there is
    no session id left to match against, so this returns empty rather
    than raising out of a teardown path.
    """
    try:
        sid = os.getsid(pid)
    except ProcessLookupError:
        return set()
    listing = subprocess.run(["ps", "-A", "-o", "pid="], capture_output=True, text=True).stdout
    pgids: set[int] = set()
    for token in listing.split():
        try:
            candidate = int(token)
            if os.getsid(candidate) == sid:
                pgids.add(os.getpgid(candidate))
        except ValueError, ProcessLookupError, PermissionError:
            continue
    return pgids


class PtySession:
    """Owns one child zsh's pty, its hook channel, and its continuous drain.

    `start` must succeed before `resize`, `send`, or `size` are used;
    each raises `SessionNotStartedError` otherwise. `close` is idempotent
    and safe to call from a `finally` block regardless of how far `start`
    got.
    """

    def __init__(
        self,
        *,
        cwd: Path,
        shell: str = "/bin/zsh",
        real_zshrc: Path | None = None,
        handshake_timeout: float = DEFAULT_HANDSHAKE_TIMEOUT,
        fallback_timeout: float = DEFAULT_FALLBACK_TIMEOUT,
        terminate_timeout: float = DEFAULT_TERMINATE_TIMEOUT,
        stdout_fd: int | None = None,
        _disable_drain_for_tests: bool = False,
    ) -> None:
        # `_disable_drain_for_tests` is a private seam, not a public
        # option: it exists only so a test can prove teardown still
        # completes in bounded time when the continuous drain itself is
        # the thing that is broken, without needing to reach into the
        # thread machinery directly.
        self._cwd = cwd
        self._shell = shell
        self._real_zshrc = real_zshrc if real_zshrc is not None else Path.home() / ".zshrc"
        self._handshake_timeout = handshake_timeout
        self._fallback_timeout = fallback_timeout
        self._terminate_timeout = terminate_timeout
        self._stdout_fd = stdout_fd if stdout_fd is not None else 1
        self._disable_drain_for_tests = _disable_drain_for_tests

        self._rows = MIN_ROWS
        self._cols = MIN_COLS
        self._master_fd: int | None = None
        self._slave_fd: int | None = None
        self._pid: int | None = None
        self._exit_status: int | None = None
        self._channel: HookChannel | None = None
        self._temp_dirs: list[Path] = []

        self._drain_stop = threading.Event()
        self._drain_thread: threading.Thread | None = None

    @property
    def size(self) -> tuple[int, int]:
        """Current `(rows, cols)`, as last set by `start` or `resize`."""
        return self._rows, self._cols

    def start(self, *, rows: int, cols: int) -> SessionStart:
        """Spawn the child shell and wait for the handshake hook record.

        Tries the learner's own config first. If no handshake arrives
        within `handshake_timeout`, the child is killed and one retry is
        made against the minimal zshrc within `fallback_timeout`. If hooks
        never fire even then, raises `HooksNeverFiredError` rather than
        returning a session that would silently grade nothing.
        """
        if rows < MIN_ROWS or cols < MIN_COLS:
            raise ShellTerminalTooSmallError(rows, cols, MIN_ROWS, MIN_COLS)
        self._rows, self._cols = rows, cols

        handshake = self._attempt(use_real_config=True, timeout=self._handshake_timeout)
        if handshake is not None:
            return SessionStart(used_fallback=False, handshake=handshake)

        self._terminate_current()
        handshake = self._attempt(use_real_config=False, timeout=self._fallback_timeout)
        if handshake is None:
            self._terminate_current()
            raise HooksNeverFiredError(
                real_config_timeout=self._handshake_timeout,
                fallback_timeout=self._fallback_timeout,
            )
        return SessionStart(used_fallback=True, handshake=handshake)

    def _attempt(self, *, use_real_config: bool, timeout: float) -> Handshake | None:
        fifo_path = create_fifo()
        self._temp_dirs.append(fifo_path.parent)
        if use_real_config:
            zshrc = build_wrapper_zshrc(real_zshrc=self._real_zshrc, fifo_path=fifo_path)
        else:
            zshrc = build_minimal_zshrc(fifo_path=fifo_path)
        zdotdir = write_zdotdir(zshrc)
        self._temp_dirs.append(zdotdir)

        master_fd, slave_fd = os.openpty()
        _set_winsize(slave_fd, self._rows, self._cols)

        pid = os.fork()
        if pid == 0:
            self._exec_child(master_fd, slave_fd, zdotdir)
            os._exit(127)  # pragma: no cover - only reached if execvpe fails

        self._master_fd = master_fd
        self._slave_fd = slave_fd
        self._pid = pid
        channel = HookChannel(fifo_path)
        self._channel = channel
        self._start_drain(master_fd)

        return self._wait_for_handshake(channel, timeout)

    def _exec_child(self, master_fd: int, slave_fd: int, zdotdir: Path) -> None:
        try:
            os.close(master_fd)
            os.login_tty(slave_fd)
            os.chdir(str(self._cwd))
            env = dict(os.environ)
            env["ZDOTDIR"] = str(zdotdir)
            env.setdefault("TERM", "xterm-256color")
            os.execvpe(self._shell, [self._shell, "-i"], env)
        except OSError:
            pass

    def _wait_for_handshake(self, channel: HookChannel, timeout: float) -> Handshake | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for record in channel.poll():
                if isinstance(record, Handshake):
                    return record
            time.sleep(_HANDSHAKE_POLL_INTERVAL)
        return None

    def resize(self, rows: int, cols: int) -> None:
        """Propagate a new terminal size to the child's pty.

        Raises `TerminalTooSmallError` on the same terms as `start`, and
        `SessionNotStartedError` if called before `start` succeeds.
        Setting the pty's window size makes the kernel deliver `SIGWINCH`
        to the child's own foreground process group; nothing here has to
        send that signal itself.
        """
        if rows < MIN_ROWS or cols < MIN_COLS:
            raise ShellTerminalTooSmallError(rows, cols, MIN_ROWS, MIN_COLS)
        if self._master_fd is None:
            raise SessionNotStartedError("resize")
        _set_winsize(self._master_fd, rows, cols)
        self._rows, self._cols = rows, cols

    def install_sigwinch_forwarding(
        self,
        *,
        source_fd: int = 0,
        on_resize: Callable[[int, int], None] | None = None,
    ) -> Callable[[], None]:
        """Forward this process's own `SIGWINCH` to the child's pty.

        On each `SIGWINCH`, reads the current size of `source_fd` (the
        real controlling terminal) and calls `resize` with it, then, if
        the new size is accepted, calls `on_resize(rows, cols)` so the
        caller can recompute the status line for the new geometry. A
        resize that falls below the minimum is left uncaught by the
        handler on purpose - the terminal is still too small, which is a
        pre-existing condition `start` would already have refused, not a
        new failure to report per resize.

        Returns a callable that restores whatever `SIGWINCH` handler was
        installed before, so a caller can undo this without a second
        restoration mechanism of its own; all other terminal-state
        restoration stays inside `ui.terminal.TerminalGuard`.
        """
        previous = signal.getsignal(signal.SIGWINCH)

        def handler(signum: int, frame: object) -> None:
            rows, cols = _get_winsize(source_fd)
            try:
                self.resize(rows, cols)
            except TerminalTooSmallError:
                return
            if on_resize is not None:
                on_resize(rows, cols)

        signal.signal(signal.SIGWINCH, handler)

        def uninstall() -> None:
            signal.signal(signal.SIGWINCH, previous)

        return uninstall

    def send(self, data: bytes) -> None:
        """Write `data` to the child's pty, verbatim and unexamined.

        Used for every byte the learner types, Ctrl+C's `0x03` included:
        nothing here special-cases any byte value, which is what lets the
        child's own pty slave termios decide what it means - reaching the
        shell's foreground process group as `SIGINT`, not this process.
        """
        if self._master_fd is None:
            raise SessionNotStartedError("send")
        os.write(self._master_fd, data)

    def poll_reports(self) -> list[CommandReport]:
        """Return every completed-command report newly arrived since the last call.

        The only source of truth for what command the learner ran and how
        it exited; see `hooks.CommandReport`. Never blocks - callers loop
        this against their own timeout, the same pattern `start` uses
        internally while waiting for the handshake.
        """
        if self._channel is None:
            raise SessionNotStartedError("poll_reports")
        return [record for record in self._channel.poll() if isinstance(record, CommandReport)]

    def poll_exit(self) -> int | None:
        """Return the child's exit status if it has exited, else None.

        Non-blocking. The integrator polls this to notice a learner who ends
        the shell themselves - `exit`, Ctrl-D - which is treated as
        abandoning the exercise rather than failing it. The child is reaped
        on first observation and the status cached, so a later `close` finds
        it already gone, which `_kill_and_wait` tolerates.
        """
        if self._pid is None:
            return None
        if self._exit_status is not None:
            return self._exit_status
        try:
            reaped_pid, status = os.waitpid(self._pid, os.WNOHANG)
        except ChildProcessError:
            self._exit_status = 0
            return 0
        if reaped_pid == self._pid:
            self._exit_status = status
            return status
        return None

    def _start_drain(self, master_fd: int) -> None:
        if self._disable_drain_for_tests:
            return
        self._drain_stop.clear()
        thread = threading.Thread(target=self._drain_loop, args=(master_fd,), daemon=True)
        self._drain_thread = thread
        thread.start()

    def _drain_loop(self, master_fd: int) -> None:
        while not self._drain_stop.is_set():
            try:
                ready, _, _ = select.select([master_fd], [], [], _POLL_TIMEOUT)
            except OSError:
                return
            if not ready:
                continue
            try:
                chunk = os.read(master_fd, _DRAIN_CHUNK_SIZE)
            except OSError:
                return
            if not chunk:
                return
            with contextlib.suppress(OSError):
                os.write(self._stdout_fd, chunk)

    def _stop_drain(self) -> None:
        self._drain_stop.set()
        thread = self._drain_thread
        if thread is not None:
            thread.join(timeout=2.0)
            self._drain_thread = None

    def _signal_groups(self, pgids: set[int], sig: int) -> None:
        for pgid in pgids:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(pgid, sig)

    def _kill_and_wait(self, pid: int) -> None:
        """Signal every process group in `pid`'s session dead, then wait.

        Sends `SIGTERM` to every process group in the session first, waits
        a short grace period, then escalates to `SIGKILL` against whatever
        is still there - a process group that appeared during the grace
        period (a job started right before teardown) is covered by
        re-scanning rather than only signalling the original set.

        The drain thread, if any, is deliberately still running for the
        whole of this: a child killed mid-write to a full, undrained pty
        can sit uninterruptibly until that write completes, and keeping
        the drain alive is what unsticks it. But this must never wait
        unboundedly either - if the drain is itself disabled or dead,
        nothing will ever unstick that write, and a `close()` documented
        as safe to call regardless of state has to stay safe in that case
        too. So the final wait polls `waitpid(..., WNOHANG)` against an
        explicit deadline rather than making one blocking call; if the
        deadline passes with the child still unreaped, it gives up and
        returns, leaving an unreaped child behind rather than a `close()`
        that never does.
        """
        pgids = _session_process_groups(pid)
        self._signal_groups(pgids, signal.SIGTERM)
        time.sleep(_GRACEFUL_SIGNAL_GRACE_PERIOD)
        self._signal_groups(pgids | _session_process_groups(pid), signal.SIGKILL)

        deadline = time.monotonic() + self._terminate_timeout
        while time.monotonic() < deadline:
            try:
                reaped_pid, _ = os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                return
            if reaped_pid == pid:
                return
            time.sleep(_TERMINATE_POLL_INTERVAL)

    def _terminate_current(self) -> None:
        if self._pid is not None:
            self._kill_and_wait(self._pid)
            self._pid = None
        self._exit_status = None
        self._stop_drain()
        if self._channel is not None:
            self._channel.close()
            self._channel = None
        for fd_attr in ("_slave_fd", "_master_fd"):
            fd = getattr(self, fd_attr)
            if fd is not None:
                with contextlib.suppress(OSError):
                    os.close(fd)
                setattr(self, fd_attr, None)

    def close(self) -> None:
        """Terminate the child, if any, and remove this session's temp files.

        Idempotent and safe to call from a `finally` block regardless of
        how far `start` got, including never having been called at all.
        """
        self._terminate_current()
        for directory in self._temp_dirs:
            shutil.rmtree(directory, ignore_errors=True)
        self._temp_dirs = []
