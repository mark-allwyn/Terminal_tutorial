# CONTEXT

Terminal Teacher: a CLI trainer that teaches command-line skills by explaining a concept, then setting graded exercises inside a disposable practice directory hosted in the learner's real zsh.

Single-user tool for one person on macOS. Not a product.

Source of truth for scope: `docs/specs/2026-08-04-terminal-teacher-finding-things.md` (GitHub spec issue #1).
`docs/superpowers/specs/2026-08-04-terminal-teacher-design.md` is an earlier design doc, superseded and stale; read it only for reasoning history.

## Stack

Python 3.14 (3.14.5 local). Standard library first: `tomllib` for content, `sqlite3` for progress, `pty`/`termios`/`signal` for the shell layer.
`uv` 0.11.29 for packaging, dependency resolution, and task running. Not pip, not poetry, not pixi.
`pytest` as the test runner.
PTY tests use the standard library directly: `os`, `pty`, `fcntl`, `termios`, `subprocess`. Not `pexpect`.
An earlier version of this section named `pexpect`, written before any test existed. It was never added to `pyproject.toml` and nothing uses it, because an expect-style library encourages waiting on terminal output, which the ADRs below forbid.
`pyte` for interpreting a captured terminal byte stream in tests. This is what lets the reserved status line be asserted rather than eyeballed: feed pyte the app's own escapes then the forwarded child output, and check row 1.
`rich` for terminal rendering. Deliberately not Textual (see Decisions).
`ruff` for lint and format, `mypy --strict` for typing. Config lives in `pyproject.toml`.
Targets macOS and zsh exclusively.

Test command: `uv run pytest -q`

> This command does not run yet. `pyproject.toml`, the package, and the first tests are created by task #2. Until #2 merges, the command fails because the project does not exist. Do not treat that failure as a regression.

## Domain glossary

Use this vocabulary in every spec, task, commit, and review.

| Term | Meaning |
|---|---|
| Lesson | One TOML file: a concept plus its exercises. The unit of content authoring. |
| Concept | The prose shown before practice, explaining what a tool does. |
| Exercise | One task with a reference solution, ordered hints, normalization rules, and `should_fail` commands. |
| Module | A themed group of lessons, e.g. finding-things. |
| Recipe | Declarative description of a practice file tree: directories, seeded file contents, sizes, mtimes as offsets from build time. |
| Sandbox | A materialized recipe. The disposable directory the learner works in. Always under one dedicated root inside `$TMPDIR`. |
| Pristine copy | An untouched duplicate of a sandbox, used only for replay grading. |
| Reference solution | The lesson author's command. Run live to produce the expected result; expected output is never hand-written or cached. |
| Replay | Re-running a command non-interactively in a pristine copy to capture its stdout and exit code for grading. |
| Replay guard | Refuses to replay commands using `sudo`, referencing paths outside the sandbox root, or matching the deny list. |
| Attempt | One graded command handed to a verifier: its command text and the sandbox-relative cwd it ran in. The verifier does the replay itself, so replayed stdout, exit code, and elapsed time are captured during grading and recorded with the attempt, not supplied to the verifier. |
| Verdict | Result of verification: pass flag, headline, optional detail. |
| Verifier | Grades an Attempt against an Exercise. Output-match is the only one in this version. |
| Normalization | Per-exercise output comparison rules. Defaults to exact; opt-in sorted-lines and ignore-trailing-whitespace. |
| `should_fail` | Commands a lesson declares must be rejected. Guards against normalization drifting permissive. |
| Unverifiable | Outcome when a replay fails for environmental reasons. Never attributed to the learner and never recorded as failure. |
| Shell mode | The phase where the learner's real zsh owns the terminal and the app proxies bytes. |
| Status line | The reserved top terminal line holding the current task, via a scroll-region escape. |
| Hook report | A structured record (command text, exit code, cwd) written by zsh hooks to a FIFO. The only source of truth for what command ran. |
| Handshake | The first hook report, proving grading will work before a session is allowed to start. |
| Wrapper zshrc | Generated rc that sources the learner's real config guarded, then installs hooks with `add-zsh-hook`. |
| First-attempt flag | Whether the exercise was solved with no prior wrong answer and no hints. The retention signal. |
| Idiomatic solution | Shown after passing. Teaches better form without having failed the learner for not knowing it. |

## Architecture

Three layers with no terminal dependency, which is where most logic and nearly all tests live: `curriculum/` (schemas, loader, TOML content), `sandbox/` (materialization, copy, teardown), `verify/` (verifier protocol, output matching, replay guard).

Two layers that own the terminal: `shell/` (PTY session, wrapper zshrc, FIFO report channel) and `ui/` (termios snapshot and restoration, status line, pages, banner).

One integrator: `session.py` drives the state machine, `progress/` records attempts in SQLite, `__main__.py` is the CLI entry point including `--repair`.

One exercise flows: scheduler picks it, concept page renders if new, sandbox is built from the recipe, the reference solution runs in a pristine copy to produce the expected result, the task prints and the status line is set, shell mode starts, each completed command arrives over the FIFO and is graded by replay, the verdict page renders, the attempt is recorded, the sandbox is torn down in a `finally`.

Two mechanisms are load-bearing and must not be replaced with the obvious alternative:

The app learns what command ran from **hook reports over a FIFO**, never by parsing the PTY output stream. Line editing, history recall, and tab completion mean screen output is not a reliable record of what was typed.

The app grades by **replaying the command in a pristine copy**, never by capturing the learner's live stdout. PTY output interleaves the prompt, syntax highlighting, and autosuggestion redraws with no reliable boundary.

The app **never implements a terminal emulator.** It forwards bytes and reserves one line.

## Conventions

Test-first. Write the failing test, then the code.

Never use `sleep` as synchronization in tests. Wait on the handshake or on specific expected output, with an explicit timeout. Inject clocks rather than reading wall time.

PTY tests run against a generated minimal zshrc, never the developer's real config, so they do not depend on whose machine they run on.

A flaky test gets fixed or deleted. Never retried, never marked xfail to make CI green.

Never log, print, or persist the child shell's environment. The learner's `.zshrc` exports live API keys.

All terminal *restoration* goes through the single context manager in `ui/terminal.py`, wired to normal exit, the exception path, `atexit`, `SIGTERM`, and `SIGHUP`.
Other modules may emit escape sequences that change terminal state - `ui/statusline.py` necessarily does, to set the scroll region - but every such change must be undone by that one restoration path, which is unconditional and idempotent rather than a record of what was set.
An earlier version of this rule said nothing else may emit escape sequences at all, which is not achievable: something has to write the scroll region. The property that matters is single-owner *recovery*, not single-owner emission.

Content validation raises named exceptions identifying the offending file and field, so a broken lesson fails at load with a usable message.

Markdown: one full sentence per line. Never use an em dash; use a plain `-`.

Commit messages carry no agent co-author line.

Lint and typing are enforced by `ruff` and `mypy --strict` via `pyproject.toml`. Do not restate their rules here.

Wider standards live in `~/.claude/CLAUDE.md`.

## Decisions (ADRs)

Newest first. Binding on /triage and /build.

2026-08-05 - `mdfind` is taught in the concept only, never as a graded exercise - Spotlight does not index a freshly built sandbox under `$TMPDIR`, so every `mdfind` query returns empty there, which makes a correct answer and its `should_fail` indistinguishable and the exercise ungradable by outcome; graded exercises use only tools that read the sandbox directly, which is `find`, `fd`, and `rg`. The finding-things lesson originally shipped an `mdfind` exercise; it was replaced with an `rg -l` (files-with-matches) exercise when outcome grading landed, and `mdfind` was dropped from the lesson's `requires`.

2026-08-06 - The GitHub repo, the local working directory, the package, and the CLI are all named `terminal-teacher`; the Python import package stays `terminal_teacher`, since Python import names use underscores. This reconciles an earlier deliberate mismatch, where the repo was `Terminal_tutorial` and the directory `Terminal_Teacher`, renamed on request so the name is consistent everywhere.

2026-08-04 - Success is measured from the learner's shell history, not from in-app completion - the app cannot be trusted to grade its own effect; baseline is ~25 commands/day with `rg`, `jq`, `mdfind`, `pbcopy`, `fzf` and `!$` at zero.

2026-08-04 - Shell configuration is a manual one-off prerequisite, never an app feature - safely editing someone's `.zshrc` is genuinely hard, and it only needs doing once.

2026-08-04 - The byte proxy must drain the PTY continuously, not only when it wants to read - verified by spike: p10k emits a great deal per prompt, and once the PTY buffer fills the shell blocks on write and stops making progress entirely. An app that reads only on demand deadlocks the shell.

2026-08-04 - Never synchronise on terminal output, in the app or in tests - verified by spike: matching on a prompt string fails because p10k rewrites the prompt. Synchronise on hook reports arriving over the side channel. A test that waits for a prompt is a flaky test.

2026-08-04 - Neither `PROMPT` nor `RPROMPT` can carry the task; the reserved status line is the only mechanism - Powerlevel10k owns and regenerates both, so anything set in an rc file is overwritten on the first redraw. Originally recorded for `RPROMPT` only; the spike showed `PROMPT` behaves identically.

2026-08-04 - The reserved status line works: `DECSTBM` protects row 1 against forwarded child output - verified by spike with `pyte`, 40 lines of shell output scrolled beneath an intact status line. Hooks installed with `add-zsh-hook` after sourcing the real config survive oh-my-zsh and p10k, and reported command text plus exit codes correctly.

2026-08-04 - Recipes are declarative and seeded, with mtimes as offsets from build time - non-deterministic trees make output comparison intermittently fail, which is indistinguishable from the learner being wrong.

2026-08-04 - Reference solutions run live; expected output is never cached or hand-written - hand-written expected output is where lesson bugs come from and it rots when a tool changes a default.

2026-08-04 - Pass on outcome, teach on form - a correct result always passes, then the idiomatic solution is shown; failing correct outcomes would train the learner to guess what the app wants.

2026-08-04 - Grade by replaying in a pristine sandbox copy, not by capturing live stdout - PTY output has no reliable boundary between command output and shell chatter.

2026-08-04 - Commands are reported by zsh hooks over a FIFO, never scraped from the PTY stream - line editing makes screen output an unreliable record of what ran.

2026-08-04 - `rich` for rendering, not Textual - Textual owns the terminal and runs its own async event loop, which conflicts directly with a raw PTY byte proxy.

2026-08-04 - Sequential handoff with a reserved status line, not app-rendered split panes - embedding a live shell in a pane means writing a terminal emulator.

2026-08-04 - The learner practises in real zsh inside a PTY, not in a simulated prompt - transfer to the real terminal is the entire point, and a simulation would train reflexes against reimplementations of the real keybindings.

2026-08-04 - macOS and zsh only, single user, no portability layer - generalising would multiply risk in the riskiest module for no benefit the learner would feel.

## Out of scope

Mirrors spec issue #1. No `.out-of-scope/` folder exists yet.

Shell configuration: wiring fzf keybindings, installing zoxide, repairing aliases, moving API keys out of `.zshrc`. Manual, done before the app is used.

Portability: no bash, no Linux, no other plugin stacks.

The ambient shell coach that watches real commands and nudges. Deferred because it is structurally blind to the learner opening Finder, which is the actual problem.

Text-processing content: no `sed`, `awk`, or `cut` lessons. Not this learner's work.

Pipes and composition as a module. History shows competent pipe use already.

Filesystem-state grading, so no bulk rename or delete exercises. Needs a fourth verifier whose equivalence rules are fussy.

Deferred past this version: the keystroke verifier and latency grading, the command-shape verifier, spaced repetition, the adoption-metrics stats page, and the five other modules (opening things, reading without opening, organising, clipboard, in-line editing shortcuts).
