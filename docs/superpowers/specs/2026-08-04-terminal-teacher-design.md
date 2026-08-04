# Terminal Teacher: Design

Date: 2026-08-04
Status: Approved

## Purpose

A CLI application that trains the user to work faster in the terminal and reach for the mouse less often.

It teaches a concept, then makes the user practise it against exercises whose correctness the app verifies.
Practice volume is the point: the app is a trainer that gets opened for ten minutes a day, not a tutorial that gets finished once.

The user's stated pain points are finding files and folders, searching file contents, and launching applications without a GUI.

## Success Criteria

1. A session can be completed end to end: concept presented, exercise attempted in a real shell, verdict returned, progress recorded.
2. Exercises are verified by outcome, so any correct solution passes regardless of which tool the user reached for.
3. The user practises in their own zsh, with their own config, keybindings, and aliases, so what they learn transfers directly.
4. Reflex-type skills (keybindings, history recall) are graded on latency, not just correctness.
5. Failed exercises resurface on a spaced-repetition schedule until they are reliably answered cold.
6. The app never leaves the user's terminal in a broken state, under any failure.
7. Adding curriculum content requires editing data files only, never Python.

## Non-Goals

The following were considered and deliberately excluded from this version.

**Filesystem-state diffing.**
Grading bulk file operations (renames, moves, `find -delete`) on the resulting tree rather than on stdout.
This requires a fourth verifier and the equivalence rules are fussy: permissions, timestamps, ordering, and what counts as "the same tree".
Deferred until the first three verifiers are proven in use.
Its absence is why bulk file operations, `sed`, `awk`, job control, and quoting are out of the initial curriculum.

**Ambient shell coaching.**
A persistent zsh hook that observes the user's real day-to-day commands and prompts them toward better habits ("that is the fourth `cd ../../..` today, you have `z`").
This is likely the highest-value feature long term, because it teaches against actual habits rather than a curriculum's guess at them.
It is also a different product with a different risk profile: always-on, reading real history, no sandbox.
Out of scope here, worth revisiting once the trainer exists.

**Non-macOS support.**
The app targets macOS and zsh only.
This is what makes PTY work tractable and lets the curriculum use `open`, `pbcopy`, and `mdfind` as first-class content.

**Shells other than zsh.**
The hook mechanism is zsh-specific.

## Key Decisions

Each of these was chosen against named alternatives.
The reasoning is recorded because the alternatives are all defensible and a future reader will wonder.

### Exercises run in a sandbox for filesystem work, live and read-only for app launching

Rejected: sandbox-only, which cannot teach `open -a` or searching the user's real files.
Rejected: real-machine-only, where verification is guesswork on a filesystem the app did not build and one bad exercise damages real data.

The split costs two verification paths instead of one, but the user's goals straddle the line and either pure model would drop real content.

### The user practises in real zsh inside a PTY

Rejected: an app-owned prompt built on `prompt_toolkit`, which is far simpler but is a simulation.
The user would drill `Ctrl+R` against a reimplementation of `Ctrl+R`, and if their real zsh binds that key to fzf they would be training the wrong reflex.
Transfer to the real terminal is the entire point of the product, so a faithful environment is not negotiable.

Rejected: driving tmux, which deletes the hardest code by handing terminal management to a battle-tested tool.
But tmux owns the input stream, so raw keystroke capture becomes impossible and the latency-graded reflex drills go away.
Those drills are where the mouse-reduction goal actually lives.

The PTY is the riskiest module in the project.
It is acceptable because the risk is contained in one place with a known shape, rather than spread across the codebase.

Being the byte proxy yields all three verification signals from one mechanism: raw keystrokes, completed commands, and sandbox state.

### Sequential handoff with a reserved status line, not a split pane

The app prints the concept and task, then drops into shell mode as a thin byte proxy.
It reserves the top line of the terminal with the `DECSTBM` scroll-region escape, so zsh scrolls normally underneath a persistent bar showing the current task and progress.
The task is also injected into `RPROMPT` so it sits next to the cursor.

Rejected: app-rendered split panes.
Embedding a live shell in a pane means parsing escape sequences into a screen buffer and handling cursor addressing, colours, alternate screen, and resize.
That is writing a terminal emulator, which is an order of magnitude more work than the PTY proxy and entirely off the critical path.

The load-bearing property: **the app never implements a terminal emulator.**
It forwards bytes and owns one line.

### Commands are reported over a side channel, never scraped from the terminal

The wrapper zshrc installs `preexec` and `precmd` hooks that write structured records (command text, exit code, cwd) to a FIFO the app reads.

Recovering the command from the PTY output stream is unwinnable.
By the time bytes reach the screen the user may have moved the cursor, killed a word, recalled from history, or tabbed through a completion, and the visible text is not a reliable record of what ran.

The hook is the source of truth for "what command ran".
The keystroke tap is the source of truth for "what keys were pressed".
They answer different questions and stay separate.

### Verification runs on a replay in a pristine sandbox copy

The app takes the command text from the hook and re-executes it non-interactively in a fresh copy of the sandbox, capturing stdout and exit code.
The reference solution gets identical treatment in its own copy.
Two clean rooms, the same conditions, no parsing.

The user's live run exists for their own feedback.
Grading happens on the replay.

This exists because capturing the user's stdout from the PTY has the same problem as capturing their command text: their output is interleaved with their prompt and their plugins' chatter, with no reliable boundary.

Consequence to be aware of: replay grading assumes single-command exercises whose result does not depend on state the user built up earlier in the session.
That holds for every exercise type in this version.
Multi-step, state-accumulating exercises would need to be graded against the live sandbox instead, and are part of what the deferred state-diffing verifier would bring.

### No Textual

Textual wants to own the terminal and run its own async event loop, which conflicts directly with a raw PTY byte proxy that also wants to own the terminal.

The app's UI is a byte proxy plus a handful of static full-screen pages, so `rich` for rendering plus a plain state machine is sufficient.
A richer stats dashboard, if wanted later, can be a separate screen that runs when no shell is live.

### Pass on outcome, teach on form

If the user's output matches the reference, they pass, always, even if they got there by a baroque route.
The verdict page then shows the idiomatic solution and explains why it is better.

Never failing a correct outcome is what stops the app from training the user to guess what it wants instead of how to use a terminal.

### Grading is incremental

Every completed command is graded as it arrives, so the status line confirms success the moment it happens.
The user is never left wondering whether they are done, and can keep experimenting afterwards at no cost.

The scheduler records whether the exercise was solved on the first attempt.
Exploration after that is not penalised.

## Architecture

Seven components.
The first three have no terminal dependency, which puts the majority of the logic under ordinary unit tests.

| Component | Responsibility | Depends on |
|---|---|---|
| `curriculum` | Load and validate lesson files into typed objects | nothing |
| `sandbox` | Materialize a throwaway tree from a recipe, tear it down | nothing |
| `verify` | Three verifiers behind one protocol, returning a `Verdict` | curriculum, sandbox |
| `shell` | Spawn zsh in a PTY, proxy bytes, tap keystrokes, read hook reports | nothing |
| `progress` | SQLite store and the spaced-repetition scheduler | curriculum |
| `ui` | Full-screen pages, startup banner, reserved status line | nothing |
| `session` | State machine driving all of the above | all |

### Layout

```
terminal_teacher/
  __main__.py             entry point, argument parsing, --repair
  session.py              state machine, the run loop
  ui/banner.py            startup ASCII art plus narrow fallback
  ui/pages.py             concept, verdict, stats screens
  ui/statusline.py        scroll-region reservation, status bar
  ui/terminal.py          termios snapshot and restoration context manager
  shell/pty_session.py    spawn, byte proxy, SIGWINCH
  shell/keytap.py         raw input tap, key normalization, timing
  shell/hooks.py          wrapper zshrc generation, FIFO report channel
  sandbox/recipe.py       recipe schema and validation
  sandbox/builder.py      materialize, copy, teardown
  curriculum/models.py    Lesson, Exercise dataclasses
  curriculum/loader.py    parse and validate lesson files
  curriculum/lessons/     content, TOML
  curriculum/recipes/     sandbox recipes, TOML
  verify/base.py          Verdict, Verifier protocol, Attempt
  verify/output_match.py
  verify/command_shape.py
  verify/keystroke.py
  progress/store.py       SQLite, schema versioning
  progress/scheduler.py   spaced repetition
```

### Startup banner

Hand-authored static ASCII art reading "Terminal Teacher", in `ui/banner.py`.
Not generated with `pyfiglet`: no dependency, no surprise rendering, and the art can be tuned by hand.
A compact single-line fallback is used when the terminal is narrower than the art.
Shown at startup only, not between exercises, where it would only consume screen space.

## Exercise Lifecycle

1. Scheduler selects the next due exercise.
2. If it introduces a new concept, render the concept page and wait for a keypress.
3. Sandbox manager builds the exercise's recipe into a fresh temp directory.
4. For `output_match` exercises, run the reference solution in a second pristine copy and capture expected stdout and exit code.
5. Print the task, set the status line, enter shell mode.
6. Spawn zsh in the sandbox with the wrapper zshrc.
7. Keystrokes flow through the tap; completed commands arrive over the FIFO and are graded on arrival via replay.
8. Exit shell mode on `Ctrl+D` or the `done` command.
9. Render the verdict page: outcome, the user's solution, the idiomatic solution and why it is preferable.
10. Scheduler records outcome, first-attempt status, and timing.
11. Sandbox torn down in a `finally`.

### In-shell commands

- `hint` escalates through the lesson's hints in order.
- `skip` abandons the exercise and records it as failed for scheduling purposes.
- `done` ends the exercise.
- `Ctrl+C` is deliberately left alone and passes to the shell, since the user needs it for real work.

### Deterministic sandbox generation

Recipes are declarative (a tree spec plus seeded content generation), not arbitrary setup scripts.
The seed derives from the exercise id.
File mtimes are set explicitly as offsets from build time, so a task like "modified in the last three days" means the same thing on every run and in both the user's copy and the reference copy.

Without determinism, output comparison is a coin flip on any exercise involving time or file size, and the resulting intermittent failure is indistinguishable from the user being wrong.

### Reference solutions are never cached

Lesson authors write the solution command, not its expected output.
Hand-written expected output is the main source of lesson bugs, and it rots as soon as a tool changes a default.
The extra subprocess per exercise is negligible.

## Verification

### Protocol

```python
@dataclass
class Verdict:
    passed: bool
    headline: str
    detail: str | None = None

class Verifier(Protocol):
    def verify(self, attempt: Attempt, exercise: Exercise) -> Verdict: ...
```

`Attempt` carries the command text, exit code, replayed stdout and stderr, cwd, and the keystroke sequence with monotonic timestamps.

### OutputMatch

Compares replayed stdout and exit code against the reference, under the exercise's declared normalization rules.

Normalization defaults to exact match, with opt-in `sort_lines` and `ignore_trailing_whitespace`.
Most file-listing exercises set `sort_lines`, because `find` and `fd` do not agree on ordering and neither is wrong.

### CommandShape

For exercises whose effect cannot be captured: launching an application, copying to the clipboard, revealing a file in Finder.

Assertions are declared per exercise (`must_use`, `must_have_flags`, `arg_matches`, `must_not_use`) and evaluated against a shell-aware tokenization rather than a regex over the raw string, so quoting and pipes do not fool them.

This verifier is honestly weaker than the others: it confirms the user typed the right shape of command, not that the application actually opened.
For a small number of exercises that is a fair trade against not teaching them at all.

### Keystroke

Takes an expected key sequence and a time budget, reading normalized key names from the tap.

It reports two failure modes distinctly, because they mean different things:

- Wrong keys, with an explanation ("`Home` works, but it will not follow you to a remote box, `Ctrl+A` will").
- Correct but slow ("correct, but 2.3 seconds is a reach, not a reflex").

The latency check is the point of this verifier.
A keybinding the user has to stop and think about has not been learned, and a verifier that ignored timing would mark it learned anyway.

### Replay safety guard

The app refuses to replay a command that uses `sudo`, references paths outside the sandbox root, or matches a small deny list.
Such attempts are graded on command shape instead, with a note explaining why.

Without this, a mistyped destructive command would run twice, the second time at the app's initiative.

## Curriculum

Six modules, roughly 55 exercises.

| Module | Content | Verifiers |
|---|---|---|
| Finding files | `find`, `fd`, `mdfind` | output_match |
| Searching contents | `rg`, `grep`, context flags | output_match |
| Launching and clipboard | `open`, `open -a`, `open -R`, `pbcopy`, `pbpaste` | command_shape |
| Line movement | `Ctrl+A`/`E`/`W`/`U`, `Alt+B`/`F` | keystroke |
| History recall | `Ctrl+R`, `!!`, `!$`, `cd -` | keystroke, output_match |
| Pipes and composition | pipelines, `xargs`, `sort`, `uniq`, `wc` | output_match |

The last three modules are what serve the mouse-reduction goal most directly.
Knowing `find` saves a Finder window occasionally.
Having `Ctrl+R` in the fingers changes how every terminal session goes.

### Lesson format

TOML, one file per lesson:

```toml
id = "find-by-size"
module = "finding-files"
title = "Filtering find results by size"
requires = ["find"]
concept = """
Prose introducing the concept.
"""

[[exercise]]
id = "find-by-size.1"
type = "output_match"
task = "List every .log file under logs/ larger than 1KB."
recipe = "log-heap"
solution = "find logs -name '*.log' -size +1k"
normalize = ["sort_lines"]
hints = [
  "find takes a -size predicate",
  "sizes take a suffix: k, M, G",
]
should_fail = ["find logs -name '*.log'"]
```

Two fields carry more weight than they appear to.

`should_fail` lists commands the verifier must reject.
This is how normalization that has grown too permissive gets caught before it starts passing wrong answers.

`requires` lists the binaries the lesson needs.
Checked once at startup, so a missing `fd` or `rg` marks the lesson unavailable with a clear message instead of failing three exercises into a session.

Recipes live in their own files and are referenced by name, so a tree is authored once and reused by every exercise that needs it.

## Error Handling

### Terminal restoration

The highest-priority failure path.
For a terminal application the worst outcome is not a crash, it is a crash that leaves the terminal in raw mode with no echo, the cursor hidden, and the scroll region clamped to one line.
That reads as "this tool broke my computer" even though the fix is one escape sequence.

All terminal mutation goes through a single context manager in `ui/terminal.py` that snapshots termios at startup and reverses everything it changed.
Restoration is wired into four paths: normal exit, the exception path via `finally`, `atexit`, and handlers for `SIGTERM` and `SIGHUP`.

Restoration is idempotent and does not depend on knowing the prior state precisely: full-window `DECSTBM`, show cursor, leave alternate screen, restore the termios snapshot.

A `terminal-teacher --repair` flag emits those sequences and nothing else, so anything that escapes the handlers is a one-command fix rather than a lost terminal session.

### Sandbox containment

One dedicated root under `$TMPDIR`, one fresh directory per exercise beneath it.

Every path a recipe declares is resolved and asserted to be inside that root.
The curriculum validator rejects recipes containing `..` at load time, so a bad lesson fails when it is written rather than when someone runs it.

Teardown happens in a `finally`, plus a startup sweep for orphaned sandboxes older than a day.
The parent process never `chdir`s into the sandbox; only the child shell does.

### The user's zsh config is untrusted input

Not through any fault of the user's: a config can be slow, broken, or interactive.

The wrapper sources the real config guarded, so a failure there does not take the shell down.
Hooks are installed with `add-zsh-hook` after sourcing, so a config defining its own `precmd` does not clobber the app's.

The app then waits for a handshake from the hook before the first exercise starts.
If it does not arrive within a few seconds, the shell is killed and retried once with a minimal zshrc, and the user is told their config did not come up, so an unfamiliar environment is explained rather than mysterious.

If hooks never fire, nothing can be graded.
That is a clear refusal at session start, not a session that silently marks everything correct.

### The report channel must not wedge the shell

The app opens the FIFO non-blocking, and hook writes are best-effort with a short timeout.

If the app dies mid-exercise the user's shell keeps working and their terminal comes back.
A blocking write to a FIFO with no reader would hang the shell at every prompt, which is a considerably worse bug than losing an exercise.

### Unverifiable is distinct from wrong

If a replay errors because a tool crashed or because of a bug in the app, the outcome is recorded as unverifiable and is not held against the user.

Conflating the app's failures with the user's mistakes would poison the scheduling data and produce drilling on exercises already mastered.

### Remaining cases

- Missing binaries: caught by the startup `requires` check; affected lessons are excluded from scheduling with a note on what to install.
- `SIGWINCH`: forwarded to the child, scroll region recomputed, status line redrawn.
- Terminal below a minimum size: shell mode is refused with a clear message, rather than reserving one line out of five.
- Unexpected shell exit: treated as abandonment, not failure.
- Corrupt SQLite file: moved aside and recreated, because losing streak data is annoying but failing to launch is worse.

## Progress and Scheduling

SQLite, with a schema version and forward-only migrations.

Stored per exercise: ease, current interval, due date, and an attempt history with outcome, first-attempt flag, and timing.

The scheduler builds each session's queue from what is due.
An exercise retires once it has been passed on the first attempt, with no hints used, on three consecutive occasions falling on three different days.
The different-days requirement matters: three passes inside one session measures short-term memory, not learning.
A failed exercise resets that count and resurfaces sooner.

Timing is stored for every attempt, including passes, because for keystroke exercises latency is the signal being trained and its trend over time is the evidence the training is working.

## Testing

### The curriculum as a test fixture

The most valuable test in the project.
One parametrized test walks every exercise in every lesson file and asserts that the reference solution passes its own verifier, and that every `should_fail` entry is rejected.

This catches broken solutions, recipes that do not contain the files the task describes, normalization that has drifted permissive, and tool-version changes that silently altered output.
Adding a lesson adds its own tests for free, which is what keeps content authoring from becoming a source of quiet rot.
No PTY needed, so it runs in seconds.

### Determinism

Build a recipe twice from the same seed and assert identical trees down to content hashes and relative mtimes.

Non-determinism here would not crash anything.
It would make output matching intermittently fail, and an intermittent grading failure is indistinguishable from the user being wrong, which makes it the bug most worth preventing structurally.

### Unit tests

- Verifiers: table-driven over normalization rules, tokenization against quoting and pipes and `--` separators, keystroke sequences at the timing boundaries. No filesystem needed for `command_shape` or `keystroke`.
- Sandbox: recipe-to-tree, path-escape rejection, teardown completeness.
- Scheduler: interval and due-date logic against an injected clock, so there is no wall-clock dependence.
- Curriculum loader: schema validation, rejection of malformed lessons.

### PTY integration tests

A small, deliberate set with `pexpect`:

- The hook handshake arrives.
- A typed command produces the correct FIFO report with the correct exit code.
- The tap normalizes `Ctrl+A`, `Alt+B`, and arrow keys correctly.
- `SIGWINCH` is forwarded and the scroll region recomputed.
- The scroll region is set on entry and released on exit.

Small and deliberate because these are the tests most likely to rot.
They run against a minimal zshrc so they never depend on whose machine they are on.

### Terminal restoration

Deliberately crash a session in a subprocess under a PTY, then assert the restoration sequences were emitted and termios was restored.

Awkward to write, but it protects the failure mode with the worst blast radius, which earns the awkwardness.

### End to end

One test drives a full session under a PTY: banner, concept page, exercise, typed solution, pass, then asserts the row landed in SQLite with the correct first-attempt flag.

It exists to catch wiring mistakes between components that no unit test can see.

### Flakiness policy

PTY tests are the flake risk in this project, so the policy is that a flake is fixed or the test is deleted, never retried.

Concretely: explicit timeouts everywhere, an injected clock, a minimal zshrc, and no `sleep` used as synchronization.
Tests wait on the handshake or on specific expected output, never on a duration.

### Static analysis

`ruff` and `mypy --strict` across the codebase, with the pure modules held to it strictly from the start.

### Approach

Implementation is test-first.
The shape suits it: the pure modules are trivially testable, and the PTY layer benefits most from having its contract pinned before the fiddly code is written.
