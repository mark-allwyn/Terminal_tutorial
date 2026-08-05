# Terminal Teacher - drive a full session and record attempts

Design for GitHub task #6.
This is the integrator: the run loop that ties every other layer into the first version the learner actually runs.

Source of truth for scope and acceptance: GitHub issue #6, under spec #1.

## Goal

`uv run terminal-teacher` starts a session.
It prints a banner, presents a concept, sets each exercise in the learner's real zsh inside a disposable sandbox, grades each command by outcome as it arrives, and records every attempt in SQLite.

## Modules

New, in the task's scope:

- `terminal_teacher/session.py` - `run_session(...)`, the state machine.
  Dependency-injected so it is testable without a real terminal: it takes the curriculum, the progress store, the verifier, the terminal guard, the input and output file descriptors, a clock, and the `real_zshrc` path.
- `terminal_teacher/__main__.py` - the `terminal-teacher` entry point.
  Parses arguments including `--repair`, prints the banner once, builds the curriculum and the store, and calls `run_session`.
- `terminal_teacher/ui/banner.py` - a hand-authored ASCII "Terminal Teacher" banner, with a compact single-line fallback when the terminal is narrower than the art.
  Shown at startup only.
- `terminal_teacher/ui/pages.py` - the concept page, the verdict page, hint lines, and startup messages, rendered with `rich`.
- `terminal_teacher/progress/store.py` and `terminal_teacher/progress/errors.py` - the SQLite attempt store.

Approved change outside the task's original scope:

- `terminal_teacher/shell/hooks.py` - `hint`, `skip`, and `done` are defined as no-op shell functions in the generated zshrc, so they run cleanly and are reported by the existing hooks without a "command not found" error.
  Recognising them from reported command text alone would print a shell error before the app could respond, which would feel broken in the one version the learner runs.

## Run loop

1. Print the banner once.
2. Exclude any lesson whose `requires` binaries are absent, checked with `shutil.which`, and print a message naming what to install.
3. For each remaining lesson: render the concept page, wait for a keypress, then set each exercise in turn.

Per exercise:

1. Build the sandbox from the recipe.
2. Set the status line to the task text.
3. Start a `PtySession` in the sandbox, under the terminal guard's raw mode, with SIGWINCH forwarding wired to recompute the status line on resize.
4. Forward the learner's stdin to the child; the session's own drain thread already forwards the child's output to stdout.
5. Grade each `CommandReport` as it arrives, converting the report's absolute cwd to a sandbox-relative `Attempt.cwd` for the verifier.
6. Tear the sandbox down in a `finally`, then render the verdict page.

Control commands, recognised from the reported command text:

- `hint` escalates through the exercise's hints in order and increments the hint count; past the last hint it says so.
- `skip` abandons the exercise and records a failure.
- `done` ends the exercise.

## Grading and outcomes

A command that is not a control command is graded by the output-match verifier from task #4.

- A passing command shows success in the status line the moment it happens, then the exercise auto-advances to the verdict page.
  Requiring `done` after a correct answer would add a step with no purpose.
- A failing command marks the exercise as no longer first-attempt and leaves the shell open for another try.
- An unverifiable command prints a discreet note and is never counted against the learner, per the task #4 contract.

Recorded outcome is one of `pass`, `fail`, or `abandoned`:

- any passing command gives `pass`;
- `skip` gives `fail`;
- `done` without a pass, or an unexpected shell exit, gives `abandoned`, which is never a skill failure.

The first-attempt flag is true only when the exercise was solved on the first command with no prior wrong answer and no hint.

## Verdict page

Shows the outcome, the learner's command, and the idiomatic solution, which is the exercise's reference solution.
When the learner's passing command differs from it, the page contrasts the two with a brief rationale.
A richer per-exercise rationale would need a new field on the exercise model and is deliberately left as a follow-up rather than expanding this task further.

## Progress store

SQLite, one row per attempt: exercise id, outcome, first-attempt flag, elapsed time, hint count.
The schema is versioned with `PRAGMA user_version`.
A file that fails to open or read as a database is renamed aside, with a timestamp suffix, and recreated, so a corrupt database never crashes startup.

## Error handling

- A lesson missing a required binary is excluded at startup, not mid-session.
- A corrupt database is moved aside and recreated.
- An unexpected shell exit is treated as abandonment, not failure.
- All terminal restoration stays inside `ui.terminal.TerminalGuard`; the loop adds no second restoration path.

## Testing

- `tests/test_progress.py` covers the store with no PTY: the recorded fields, the schema version, and corrupt-database recovery.
- `tests/test_session_e2e.py` drives a full session of a small injected curriculum under an outer PTY.
  It feeds a keypress, a solving command, and `done`, then asserts the recorded row.
  It synchronises on process exit and on hook reports, never on terminal output, and injects an empty `real_zshrc` so it does not depend on whose machine it runs on.
- The generated `hint`/`skip`/`done` functions are asserted as a pure-string check on the zshrc text, with no PTY.

## Out of scope

Everything the other tasks own: curriculum, sandbox, verify, and the shell module beyond the three control functions.
Per-exercise idiomatic rationale text.
Spaced repetition, the adoption-metrics page, and the other curriculum modules, all deferred past this version by spec #1.
