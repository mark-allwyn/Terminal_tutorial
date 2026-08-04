# Spec: Terminal Teacher - finding things at the command line

Supersedes `docs/superpowers/specs/2026-08-04-terminal-teacher-design.md`, which was written before the /think session and is now stale in its curriculum, scope, and success criteria.
That document remains useful only as a record of the design reasoning.

## Problem

Mark has only ever used terminal basics: `ls`, `cd`, `git`, and launching agent CLIs.
Six months of shell history shows about 25 commands a day, a quarter of which are `cd` and `ls` just to orient himself.
He wants to do everyday work at the keyboard instead of with the mouse, above all searching for files and searching inside them, which he has never done at the command line at all.
`rg`, `jq`, `mdfind`, `pbcopy` and `fzf` are installed on his machine and have essentially never been run.
So the problem is not that his commands are slow, it is that almost everything he does never reaches the terminal in the first place.
He needs to be shown what and how, then get enough practice that reaching for the terminal stops requiring thought.

## Solution

A CLI trainer that explains one concept, then drops the user into their own zsh inside a disposable practice directory and sets tasks against it.
It grades by outcome rather than by matching the command text: it re-runs the user's command and the lesson's reference solution in two separate pristine copies of the practice tree and compares the results.
Any command that produces the right answer passes, and the idiomatic solution is shown afterwards.
This first version covers finding files and finding text inside files, and deliberately does nothing else.

## User stories

1. As a learner, I want to read a short explanation before practising, so that I know what a tool does before being asked to use it.
2. As a learner, I want to practise in my own zsh with my own config loaded, so that what I learn transfers to my real terminal rather than to a simulation.
3. As a learner, I want to practise on throwaway files, so that I can experiment freely without risking real work.
4. As a learner, I want the current task visible while I type, so that I never have to scroll back to remember what was asked.
5. As a learner, I want any command that produces the correct result to be accepted, so that I am not penalised for solving it differently from the lesson author.
6. As a learner, I want to be shown the idiomatic solution after passing, so that I learn the shorter path without having been failed for not knowing it.
7. As a learner, I want escalating hints on request, so that I can get unstuck without abandoning the exercise.
8. As a learner, I want my terminal returned to a working state even if the trainer crashes, so that a bug in it never costs me my session.
9. As a lesson author, I want lessons to be data files that are checked automatically, so that a broken exercise fails a test instead of surprising me mid-session.

## Test points

This is a greenfield repository with no existing tests, so there is no prior art to follow.
Each task below establishes the pattern for its own layer, and later curriculum modules extend these same test points rather than adding new ones.

**`load_curriculum(path)`** - the loader's single public entry point.
Every assertion about lesson and recipe validity goes through here rather than through the dataclasses, so the schema can be restructured without rewriting tests.

**`build_sandbox(recipe)`** - returns a materialized path.
Determinism, path containment, and teardown are all asserted at this boundary.

**`OutputMatchVerifier.verify(attempt, exercise)`** - the verifier protocol boundary.
Normalization rules and the replay safety guard are tested here, with no filesystem fixtures beyond a built sandbox.

**The curriculum self-test**, parametrized over every exercise in every shipped lesson.
It asserts that each reference solution passes its own verifier and that every `should_fail` entry is rejected.
This is the highest-value test point in the project, because it makes content authoring self-checking: a broken exercise, a recipe that does not contain the files its task describes, or normalization that has drifted permissive all fail here rather than during a session.
It runs through the verifier's public interface, not its internals.

**`ShellSession` driven by `pexpect` under a real PTY.**
Asserts the hook handshake arrives, that a typed command produces a report with the correct text and exit code, that `SIGWINCH` is forwarded, and that the scroll region is reserved on entry and released on exit.
Deliberately a small set, because these are the tests most likely to rot.

**Terminal restoration**, asserted by crashing a subprocess deliberately under a PTY and checking that the restoration sequences were emitted and termios was restored.

**`run_session()`** for one end-to-end pass: banner, concept, exercise, correct command, verdict, recorded attempt.
Exists to catch wiring mistakes between layers that no unit test can see.

## Done when

- [ ] `uv run terminal-teacher` prints the ASCII banner and starts a session
- [ ] A session teaches the finding-things concept and sets at least 8 exercises
- [ ] Exercises run in the user's real zsh with his own `.zshrc` sourced
- [ ] The same exercise is passed by a correct `find` command, a correct `fd` command, and a correct pipeline
- [ ] Passing shows the idiomatic solution; `hint` escalates hints; `skip` abandons and records a failure
- [ ] The reserved status line shows the current task for the whole of shell mode
- [ ] Every shipped exercise's reference solution passes its own verifier in CI
- [ ] Every shipped `should_fail` entry is rejected in CI
- [ ] Building the same recipe twice produces identical trees by content hash and relative mtime
- [ ] After an induced crash, termios and the scroll region are restored
- [ ] `terminal-teacher --repair` restores a terminal left in a broken state
- [ ] Attempts are recorded in SQLite with a first-attempt flag
- [ ] Full test suite passes; `ruff` and `mypy --strict` are clean

## Out of scope

Settled during the /think session.

- **Shell configuration.** Wiring up fzf keybindings, installing zoxide, repairing broken aliases, and moving API keys out of `.zshrc` is a separate one-off manual job done before this app is used. The app never edits dotfiles.
- **Portability.** macOS and zsh only, this machine only. No bash, no Linux, no support for other plugin stacks.
- **The ambient shell coach** that watches real commands and nudges. Deferred, because it is structurally blind to the user opening Finder, which is the actual problem.
- **Text-processing content.** No `sed`, `awk`, or `cut` lessons. Not the user's work.
- **Pipes and composition as a module.** History shows competent pipe use already, so it would solve a problem the user does not have.
- **Filesystem-state grading.** No bulk rename or delete exercises, because grading on resulting tree state needs a fourth verifier whose equivalence rules are fussy.
- **Deferred past this version:** the keystroke verifier and its latency grading, the command-shape verifier, spaced repetition, the adoption-metrics stats page, and the five other curriculum modules (opening things, reading without opening, organising, clipboard, in-line editing shortcuts).
- **`RPROMPT` injection.** Powerlevel10k owns and regenerates `RPROMPT`, so the status line is the only mechanism for showing the task.

## Touches

Every file is new.

- `pyproject.toml`, `.gitignore` - `uv` project definition
- `terminal_teacher/curriculum/` - lesson and recipe schemas, loader, and the shipped content
- `terminal_teacher/sandbox/` - deterministic materialization and teardown
- `terminal_teacher/verify/` - the verifier protocol, output matching, replay safety guard
- `terminal_teacher/shell/` - PTY session, wrapper zshrc, hook report channel
- `terminal_teacher/ui/` - terminal state restoration, reserved status line, pages, banner
- `terminal_teacher/progress/` - SQLite attempt store
- `terminal_teacher/session.py`, `terminal_teacher/__main__.py` - the run loop and CLI
- `tests/` - all test points above

---

## Tasks

### Task 1 - Define the lesson and recipe data layer, and author the finding-things content

**Type:** AFK

**What:** A `uv` project skeleton plus typed schemas for lessons and sandbox recipes, a loader that validates them and resolves cross-references, and the eight to ten finding-things exercises authored as data.

**Why:** Satisfies the done-criteria for shipped exercise content, and is the prerequisite for the curriculum self-test that makes every later content addition self-checking.

**Covers:** User stories 1, 9.

**Acceptance:**
- [ ] `uv run` works from a `pyproject.toml` declaring Python 3.14, `pytest`, `ruff`, `mypy`
- [ ] `Lesson` and `Exercise` types carry: id, module, title, `requires` binary list, concept prose, and per-exercise task text, recipe name, reference solution, normalization rules, ordered hints, and `should_fail` commands
- [ ] `Recipe` types describe a file tree declaratively: directories, files with seeded generated content, explicit sizes, and mtimes expressed as offsets from build time
- [ ] `load_curriculum(path)` returns validated objects and raises a named error identifying the offending file and field for: unknown exercise type, missing reference solution, empty hints, a recipe reference that does not resolve, and any recipe path containing `..`
- [ ] `curriculum/lessons/finding-things.toml` ships at least 8 exercises covering `find` by name, `find` by size, `find` by mtime, `fd` equivalents, `rg` for file contents, `rg` with context, and `mdfind`
- [ ] Every exercise declares at least one `should_fail` command and at least two hints
- [ ] `curriculum/recipes/` ships the recipes those exercises reference
- [ ] Tests through `load_curriculum` cover each validation failure and a successful load of the shipped content
- [ ] Tests written for all new behaviour, through the test point above
- [ ] Full test suite passes

**Scope:** touch only `pyproject.toml`, `.gitignore`, `terminal_teacher/__init__.py`, `terminal_teacher/curriculum/**`, `tests/conftest.py`, `tests/test_curriculum.py`; do not touch any other module. Keep `conftest.py` minimal and define task-specific fixtures locally in test files, so later tasks never need to edit it.

---

### Task 2 - Materialize recipes into disposable, deterministic sandboxes

**Type:** AFK

**What:** Build a recipe into a fresh directory under a dedicated root, produce byte-identical results from the same seed, copy a sandbox for replay use, and tear everything down reliably.

**Why:** Satisfies the done-criteria for throwaway practice files and recipe determinism, without which outcome comparison is unreliable.

**Covers:** User story 3.

**Acceptance:**
- [ ] `build_sandbox(recipe)` returns a path to a fresh directory under a single dedicated root inside `$TMPDIR`
- [ ] Building the same recipe twice yields trees identical by per-file content hash and by mtime relative to build time
- [ ] File mtimes are set as offsets from build time, so an mtime-based task means the same thing on every run
- [ ] `copy_sandbox(path)` produces an independent pristine duplicate for replay grading
- [ ] Every path is resolved and asserted inside the sandbox root before creation; an attempt to escape raises a named error
- [ ] Teardown removes the tree even when the caller raises, and a startup sweep removes orphans older than 24 hours
- [ ] The calling process never changes its own working directory
- [ ] Tests written for all new behaviour, through the test point above
- [ ] Full test suite passes

**Scope:** touch only `terminal_teacher/sandbox/**` and `tests/test_sandbox.py`; do not touch curriculum, verify, shell, ui, progress, or session.

> Note: must follow Task 1. Files are disjoint, but this imports the `Recipe` schema, so it cannot be built until Task 1 is merged.

---

### Task 3 - Grade commands by outcome, via replay in a pristine sandbox

**Type:** AFK

**What:** Re-run the user's command and the lesson's reference solution in separate pristine sandbox copies, compare stdout and exit code under the exercise's normalization rules, and refuse to replay anything dangerous.

**Why:** Satisfies the done-criteria that any correct command passes, and carries the curriculum self-test that keeps content honest.

**Covers:** User stories 5, 9.

**Acceptance:**
- [ ] A `Verifier` protocol returning a verdict with a pass flag, a headline, and optional detail
- [ ] `OutputMatchVerifier` compares replayed stdout and exit code against the reference solution's, run in a separate pristine copy
- [ ] Normalization defaults to exact match, with opt-in sorted-lines and ignore-trailing-whitespace declared per exercise
- [ ] The replay guard refuses commands using `sudo`, referencing paths outside the sandbox root, or matching a small deny list, and returns a verdict explaining why rather than executing
- [ ] A replay that errors for environmental reasons returns a distinct unverifiable outcome, never a failure attributed to the user
- [ ] A parametrized test over every shipped exercise asserts its reference solution passes
- [ ] The same test asserts every `should_fail` command is rejected
- [ ] The same exercise passes when solved with `find`, with `fd`, and with a pipeline
- [ ] Tests written for all new behaviour, through the test point above
- [ ] Full test suite passes

**Scope:** touch only `terminal_teacher/verify/**`, `tests/test_verify.py`, `tests/test_curriculum_solutions.py`; do not touch curriculum, sandbox, shell, ui, progress, or session.

> Note: must follow Tasks 1 and 2. Files are disjoint, but this imports both the curriculum schema and the sandbox builder.

---

### Task 4 - Host the user's real zsh in a PTY under a reserved status line

**Type:** HITL

**What:** Spawn the user's actual zsh inside a given directory, proxy bytes both ways, receive each completed command over a side channel, reserve the top terminal line for the current task, and restore the terminal on every exit path.

**Why:** Satisfies the done-criteria for practising in the real shell, the persistent status line, and terminal restoration. This is the project's core technical bet.

**Covers:** User stories 2, 4, 8.

**Acceptance:**
- [ ] `ShellSession` spawns zsh in a given working directory using a generated wrapper zshrc that sources the user's real config guarded against failure, then installs hooks with `add-zsh-hook` after sourcing
- [ ] Completed commands are reported over a non-blocking FIFO carrying command text, exit code, and cwd; hook writes are best-effort with a short timeout so a dead reader cannot wedge the shell
- [ ] A startup handshake is required before the session is considered ready; on timeout the shell is killed, retried once with a minimal zshrc, and the fallback is reported to the user
- [ ] If hooks never fire, the session refuses to start rather than silently failing to grade
- [ ] The top terminal line is reserved with a scroll-region escape, holds arbitrary status text, and the region is released on exit
- [ ] `SIGWINCH` is forwarded to the child, with the scroll region recomputed and the status line redrawn
- [ ] A terminal below a minimum size refuses shell mode with a clear message
- [ ] `Ctrl+C` reaches the shell rather than the app
- [ ] All terminal mutation goes through one context manager that snapshots termios and reverses every change, wired into normal exit, the exception path, `atexit`, `SIGTERM` and `SIGHUP`
- [ ] A `--repair` entry point emits the restoration sequences and nothing else
- [ ] Verified working against the user's real config: Powerlevel10k with instant prompt, `zsh-syntax-highlighting`, and `zsh-autosuggestions`
- [ ] The child environment is never logged or written to disk, since the user's shell exports API keys
- [ ] PTY tests use explicit timeouts and a minimal zshrc, and never use `sleep` as synchronization
- [ ] Tests written for all new behaviour, through the test point above
- [ ] Full test suite passes

**Scope:** touch only `terminal_teacher/shell/**`, `terminal_teacher/ui/__init__.py`, `terminal_teacher/ui/terminal.py`, `terminal_teacher/ui/statusline.py`, `tests/test_shell_pty.py`, `tests/test_terminal_restore.py`; do not touch curriculum, sandbox, verify, progress, or session.

---

### Task 5 - Drive a full session and record attempts

**Type:** HITL

**What:** The run loop that ties everything together: banner, concept page, task presentation, shell mode with incremental grading, in-shell `hint` / `skip` / `done`, verdict page, and an attempt written to SQLite.

**Why:** Satisfies the remaining done-criteria and is the first version the user actually runs.

**Covers:** User stories 1, 4, 6, 7.

**Acceptance:**
- [ ] `uv run terminal-teacher` prints a hand-authored ASCII banner reading "Terminal Teacher", with a compact single-line fallback when the terminal is narrower than the art, shown at startup only
- [ ] A session presents the concept, waits for a keypress, then sets each exercise in turn
- [ ] Each completed command is graded as it arrives, and the status line confirms success the moment it happens
- [ ] `hint` escalates through the exercise's hints in order; `skip` abandons and records a failure; `done` ends the exercise
- [ ] The verdict page shows the outcome, the user's command, and the idiomatic solution with a note on why it is preferable
- [ ] A correct outcome always passes, regardless of how it was reached
- [ ] Lessons whose `requires` binaries are absent are excluded at startup with a message naming what to install
- [ ] Every attempt is recorded in SQLite with exercise id, outcome, first-attempt flag, elapsed time, and hint count, against a versioned schema
- [ ] A corrupt database file is moved aside and recreated rather than crashing startup
- [ ] An unexpected shell exit is treated as abandonment, not failure
- [ ] An end-to-end test drives a full session under a PTY and asserts the recorded row
- [ ] Tests written for all new behaviour, through the test point above
- [ ] Full test suite passes

**Scope:** touch only `terminal_teacher/session.py`, `terminal_teacher/__main__.py`, `terminal_teacher/ui/pages.py`, `terminal_teacher/ui/banner.py`, `terminal_teacher/progress/**`, `tests/test_session_e2e.py`, `tests/test_progress.py`; do not touch curriculum, sandbox, verify, or the shell module.

> Note: must follow Tasks 1 through 4. Files are disjoint, but this imports every other module.
