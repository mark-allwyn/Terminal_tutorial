"""The replay guard: refuse to replay commands that are unsafe to re-run.

Grading replays the learner's command under a real shell with the learner's
own permissions. The cwd is a sandbox copy, but that only contains what the
command reaches through *relative* paths. A command that names an absolute
path, a home path, a parent-directory escape, `sudo`, or a destructive tool
would act on the real machine, not the sandbox, so the guard refuses it before
anything runs and the verifier turns that refusal into a failing verdict that
explains why.

The guard is deliberately conservative and self-contained: it inspects the
command text without executing it, and it never has to be right about what a
command *does*, only about whether it is safe to replay.
"""

from __future__ import annotations

import shlex
from pathlib import PurePosixPath

#: Command names that are never replayed, even against a sandbox copy. Kept
#: small and focused on the destructive and privilege-changing tools; the
#: finding-things lessons need none of them.
DENY_LIST = frozenset(
    {
        "rm",
        "rmdir",
        "mv",
        "dd",
        "mkfs",
        "shutdown",
        "reboot",
        "halt",
        "kill",
        "killall",
        "chmod",
        "chown",
        "chgrp",
        "chflags",
        "ln",
        "su",
    }
)


def _tokenize(command: str) -> list[str]:
    """Split a command into shell words for inspection.

    Uses `shlex` so quotes and escapes are handled the way the shell would,
    which is what lets a quoted glob like `'*.md'` be seen as one token rather
    than mistaken for a path. Falls back to a whitespace split if the command
    does not lex (e.g. an unbalanced quote), so the guard still inspects
    something rather than letting a malformed command through unchecked.
    """
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def _path_escape_reason(token: str) -> str | None:
    """Return why `token` names a path outside the sandbox, or None."""
    if token.startswith("~"):
        return f"references a path outside the practice directory: {token!r}"
    if token.startswith("/"):
        return f"references an absolute path outside the practice directory: {token!r}"
    if ".." in PurePosixPath(token).parts:
        return f"references a path outside the practice directory: {token!r}"
    return None


def replay_rejection(command: str) -> str | None:
    """Return a human-readable reason to refuse `command`, or None if safe.

    Checks, in order: `sudo`, the deny list of destructive commands, and any
    token that names a path outside the sandbox. The first reason found is
    returned, so the message points at the most specific problem.
    """
    tokens = _tokenize(command)

    for token in tokens:
        if token == "sudo":
            return "uses sudo, which is never run during grading"

    for token in tokens:
        if token in DENY_LIST:
            return f"uses a command that is never run during grading: {token!r}"

    for token in tokens:
        reason = _path_escape_reason(token)
        if reason is not None:
            return reason

    return None
