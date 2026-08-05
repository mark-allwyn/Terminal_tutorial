"""Re-run a command non-interactively in a pristine sandbox copy.

Grading never captures the learner's live stdout; it replays the command in a
fresh copy of the practice tree and captures that. `replay` copies a built
sandbox, runs the command under a non-interactive zsh at the requested
sandbox-relative directory, captures stdout and the exit code, and tears the
copy down before returning, regardless of what the command did.

Environmental failures - a copy that could not be made, a shell that could not
be spawned, a command that timed out, or a tool that is not installed - are
reported as a `reason` on the result rather than raised, so the verifier can
turn them into a distinct `UNVERIFIABLE` outcome instead of a failure the
learner did not earn.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from terminal_teacher.sandbox import copy_sandbox, teardown_sandbox

#: Exit code a shell returns when a command cannot be found. A missing tool is
#: an environmental problem, not a wrong answer, so grading treats it as
#: unverifiable rather than a failure.
COMMAND_NOT_FOUND = 127


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """The captured outcome of one replay.

    When `reason` is set the replay did not produce a trustworthy result and
    `stdout`/`exit_code` carry no meaning; the verifier reads `reason` and
    returns an unverifiable verdict.
    """

    stdout: str
    exit_code: int
    reason: str | None = None

    @property
    def unverifiable(self) -> bool:
        """True when this replay hit an environmental problem."""
        return self.reason is not None or self.exit_code == COMMAND_NOT_FOUND


def replay(command: str, base_sandbox: Path, *, cwd: str, timeout: float) -> ReplayResult:
    """Run `command` in a fresh copy of `base_sandbox` and capture its output.

    The copy is always torn down, even if the command raises or times out. A
    non-interactive `zsh -c` is used so the command is parsed the way the
    learner's shell would parse it - globs, quotes, and pipelines included -
    without sourcing any rc file.
    """
    try:
        pristine = copy_sandbox(base_sandbox)
    except OSError as error:
        return ReplayResult("", -1, reason=f"could not prepare a practice copy: {error}")

    try:
        workdir = pristine / cwd
        # Fixed argv; the learner's command is an argument to `zsh -c`, and it
        # is only reached here after the replay guard has cleared it.
        completed = subprocess.run(
            ["/bin/zsh", "-c", command],
            cwd=workdir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return ReplayResult(stdout=completed.stdout, exit_code=completed.returncode)
    except subprocess.TimeoutExpired:
        return ReplayResult("", -1, reason=f"did not finish within {timeout:g}s")
    except OSError as error:
        return ReplayResult("", -1, reason=f"could not run the command: {error}")
    finally:
        teardown_sandbox(pristine)
