"""Generates zshrc content and parses hook reports read from the FIFO.

The hook functions installed here are the side channel described in
`CONTEXT.md`: `preexec`/`precmd`, installed with `add-zsh-hook`, write one
structured record per completed command to a FIFO, plus a handshake record
on startup. The app never learns what command ran by parsing the PTY
output stream; it waits on these records instead.

`build_wrapper_zshrc` sources the learner's real `~/.zshrc` guarded, so a
failure there cannot take the shell down, and only installs the hooks
*after* that source call: oh-my-zsh and Powerlevel10k install their own
`precmd` during sourcing, and installing after is what stops ours being
clobbered. `build_minimal_zshrc` skips the source step entirely, for the
fallback path and for every PTY test, so tests never depend on whose
machine they run on.
"""

from __future__ import annotations

import os
import shlex
import tempfile
from dataclasses import dataclass
from pathlib import Path

#: Prefix identifying a handshake record: the first thing a hook-installed
#: session emits, before anything else, proving hooks fired at all.
HANDSHAKE_PREFIX = "HANDSHAKE|"

#: Prefix identifying a completed-command record: exit code, cwd, command
#: text, in that order, joined with `_FIELD_SEP`.
REPORT_PREFIX = "REPORT|"

_FIELD_SEP = "|"


@dataclass(frozen=True)
class Handshake:
    """The first record a hook-installed session emits.

    Its presence is what lets a session be trusted before grading starts;
    see `pty_session.PtySession.start`.
    """

    zsh_version: str


@dataclass(frozen=True)
class CommandReport:
    """One completed command, as reported by the `precmd` hook.

    The only source of truth for what command ran and how it exited: never
    inferred from the PTY output stream, which line editing, history
    recall, and tab completion make an unreliable record of what was
    typed.
    """

    command: str
    exit_code: int
    cwd: str


def parse_record(line: str) -> Handshake | CommandReport | None:
    """Parse one line read from the FIFO into a `Handshake` or `CommandReport`.

    Returns `None` for a line that matches neither known prefix, so a
    reader can skip anything unrecognised rather than raising on it: the
    FIFO is a best-effort channel and a partial or malformed line must
    never crash the session that depends on it.
    """
    if line.startswith(HANDSHAKE_PREFIX):
        return Handshake(zsh_version=line[len(HANDSHAKE_PREFIX) :])
    if line.startswith(REPORT_PREFIX):
        parts = line.split(_FIELD_SEP, 3)
        if len(parts) != 4:
            return None
        _, code_text, cwd, command = parts
        try:
            exit_code = int(code_text)
        except ValueError:
            return None
        return CommandReport(
            command=_decode_field(command),
            exit_code=exit_code,
            cwd=_decode_field(cwd),
        )
    return None


#: The hook functions installed by both the wrapper and the minimal zshrc,
#: identically. `{fifo}` is substituted with a `shlex`-quoted FIFO path.
#:
#: `_tt_write_record` is the best-effort writer: it opens the FIFO
#: write-only, non-blocking, with zsh's `sysopen`. Per POSIX, opening a FIFO
#: write-only non-blocking with no reader present fails immediately
#: (`ENXIO`) instead of blocking until one appears, so a dead or absent
#: reader costs nothing worse than a skipped write. `syswrite` on that same
#: non-blocking descriptor either succeeds immediately or returns instead of
#: blocking on a full pipe buffer, so the handful of retries below is a
#: short, bounded budget rather than a real wait. Nothing here ever reads or
#: prints an environment variable: the learner's `.zshrc` exports a live API
#: key, and this channel only ever carries command text, exit code, and cwd.
_HOOK_FUNCTIONS_TEMPLATE = """\
zmodload zsh/system 2>/dev/null

_tt_write_record() {{
  local fifo={fifo}
  local fd
  if ! sysopen -w -o nonblock -u fd -- "$fifo" 2>/dev/null; then
    return 0
  fi
  local attempts=0
  while (( attempts < 3 )); do
    if syswrite -o $fd -- "$1"$'\\n' 2>/dev/null; then
      break
    fi
    (( attempts++ ))
  done
  exec {{fd}}>&- 2>/dev/null
}}

_tt_encode() {{
  local s=${{1//\\\\/\\\\\\\\}}
  s=${{s//$'\\n'/\\\\n}}
  print -r -- "$s"
}}

typeset -g _TT_LAST_CMD=""
_tt_preexec() {{
  _TT_LAST_CMD="$1"
}}
_tt_precmd() {{
  local code=$?
  if [[ -n "$_TT_LAST_CMD" ]]; then
    _tt_write_record "REPORT|$code|$(_tt_encode "$PWD")|$(_tt_encode "$_TT_LAST_CMD")"
    _TT_LAST_CMD=""
  fi
}}

hint() {{ : }}
skip() {{ : }}
finish() {{ : }}
quit() {{ : }}

autoload -Uz add-zsh-hook
add-zsh-hook preexec _tt_preexec
add-zsh-hook precmd _tt_precmd
_tt_write_record "HANDSHAKE|$ZSH_VERSION"
"""


def _hook_functions(fifo_path: Path) -> str:
    return _HOOK_FUNCTIONS_TEMPLATE.format(fifo=shlex.quote(str(fifo_path)))


def build_minimal_zshrc(*, fifo_path: Path) -> str:
    """Build a zshrc with no user configuration beyond the hooks themselves.

    Used as the fallback when the learner's real config fails to produce a
    handshake in time, and exclusively by every PTY test: tests must never
    depend on whose machine they run on, and this zshrc has nothing
    machine-specific in it beyond the FIFO path it is given.
    """
    return _hook_functions(fifo_path)


def build_wrapper_zshrc(*, real_zshrc: Path, fifo_path: Path) -> str:
    """Build a zshrc that sources `real_zshrc`, then installs hooks.

    The source is guarded only by a readability check, and its exit status
    is deliberately ignored: `source` returns the exit code of the last
    command in the file, and a great many working `.zshrc` files end on a
    command that returns non-zero, so treating that as "your config failed
    to load" produced a false warning on almost every real machine. Sourcing
    a file whose lines error does not stop the outer shell either way, so the
    hooks below still install regardless; only a config that hangs before
    reaching them can prevent that, and no exit-code test could catch that
    case anyway.

    Hooks are installed *after* the source call, never before: oh-my-zsh and
    Powerlevel10k install their own `precmd` while `real_zshrc` is sourced,
    and installing ours afterwards is what stops theirs from clobbering it.
    """
    quoted = shlex.quote(str(real_zshrc))
    guarded_source = f"if [[ -r {quoted} ]]; then\n  source {quoted} 2>/dev/null\nfi\n\n"
    return guarded_source + _hook_functions(fifo_path)


def write_zdotdir(zshrc_content: str) -> Path:
    """Write `zshrc_content` as `.zshrc` in a fresh directory and return it.

    The returned directory is meant to be set as `ZDOTDIR` for the spawned
    shell: zsh reads its startup files from `$ZDOTDIR` rather than `$HOME`
    when it is set, which is what lets a generated zshrc stand in for the
    learner's own without touching `~/.zshrc` itself.
    """
    zdotdir = Path(tempfile.mkdtemp(prefix="terminal-teacher-zdotdir-"))
    (zdotdir / ".zshrc").write_text(zshrc_content)
    return zdotdir


def create_fifo() -> Path:
    """Create a fresh FIFO in a dedicated temp directory and return its path."""
    directory = Path(tempfile.mkdtemp(prefix="terminal-teacher-fifo-"))
    fifo_path = directory / "reports"
    os.mkfifo(fifo_path)
    return fifo_path


class HookChannel:
    """Non-blocking reader over the FIFO hook-report side channel.

    Opened with `O_NONBLOCK`: a blocking open would itself stall waiting for
    the shell to open the write end, which is exactly the kind of hang this
    channel exists to avoid on the app's side of the pipe. `poll` never
    blocks and never raises on an absent writer; callers loop it against
    their own timeout, never against terminal output.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK)
        self._buffer = ""
        self._closed = False

    def poll(self) -> list[Handshake | CommandReport]:
        """Return every record newly completed since the last call.

        A FIFO read with no writer currently connected returns zero bytes
        rather than raising, and that is not a permanent end-of-file the
        way it would be for a regular file: a writer that opens later can
        still deliver data on this same descriptor, so zero bytes here just
        means "nothing to report yet".
        """
        try:
            chunk = os.read(self._fd, 65536)
        except BlockingIOError:
            chunk = b""
        if chunk:
            self._buffer += chunk.decode(errors="replace")
        records: list[Handshake | CommandReport] = []
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            record = parse_record(line)
            if record is not None:
                records.append(record)
        return records

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        os.close(self._fd)


def _decode_field(value: str) -> str:
    """Undo the `\\\\`/`\\n` escaping `_tt_encode` applies in the hook script.

    Command text and cwd are otherwise passed through a hook function's
    `print -r --`, which reproduces the raw string exactly except for the
    newline that would otherwise break the FIFO's one-record-per-line
    framing; only `\\` and newline need reversing here.
    """
    out: list[str] = []
    i = 0
    while i < len(value):
        char = value[i]
        if char == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "\\":
                out.append("\\")
                i += 2
                continue
        out.append(char)
        i += 1
    return "".join(out)
