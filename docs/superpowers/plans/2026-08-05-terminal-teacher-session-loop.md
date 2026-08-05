# Session Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the run loop that ties every layer into a session the learner runs: banner, concept, graded shell exercises, verdict, and an attempt written to SQLite.

**Architecture:** A dependency-injected `run_session` drives a per-exercise state machine over the existing `PtySession` (shell), `OutputMatchVerifier` (verify), sandbox builder, and a new SQLite progress store. Leaf modules (progress store, banner, pages, shell control functions) are pure and unit-tested; the full loop is proven by one end-to-end PTY test.

**Tech Stack:** Python 3.14 standard library (`sqlite3`, `pty`, `termios`, `argparse`, `shutil.which`), `rich` for rendering, `pytest`.

## Global Constraints

- Python >= 3.14; standard library first. Not pip/poetry; `uv` for tasks.
- `ruff` (E, F, I, UP, B, SIM) and `mypy --strict` clean; line length 100.
- Markdown and comments: one sentence per line, never an em dash, plain `-`.
- Never log, print, or persist the child shell's environment.
- All terminal restoration goes through `ui.terminal.TerminalGuard`; add no second restoration path.
- Never synchronise on terminal output, in the app or in tests; synchronise on hook reports or process exit, with explicit timeouts. Never use `sleep` as synchronisation.
- Commit messages carry no agent co-author line.
- Scope: touch only `session.py`, `__main__.py`, `ui/pages.py`, `ui/banner.py`, `progress/**`, `tests/test_session_e2e.py`, `tests/test_progress.py`, and (approved) the three control functions in `shell/hooks.py` with its test.

---

## File structure

- `terminal_teacher/progress/errors.py` - `ProgressError`, `CorruptDatabaseError`.
- `terminal_teacher/progress/store.py` - `AttemptRecord`, `ProgressStore` (open, record, recover).
- `terminal_teacher/progress/__init__.py` - exports.
- `terminal_teacher/ui/banner.py` - `render_banner(cols) -> str`.
- `terminal_teacher/ui/pages.py` - `render_concept`, `render_verdict`, `render_hint`, `render_excluded_lessons`.
- `terminal_teacher/session.py` - `Outcome`, `ExerciseResult`, helpers, `run_session`.
- `terminal_teacher/__main__.py` - `main(argv)`, `--repair`.
- `terminal_teacher/shell/hooks.py` - add `hint`/`skip`/`done` no-op functions to the hook template.

---

## Task 1: Progress store

**Files:**
- Create: `terminal_teacher/progress/errors.py`, `terminal_teacher/progress/store.py`, `terminal_teacher/progress/__init__.py`
- Test: `tests/test_progress.py`

**Interfaces:**
- Produces:
  - `AttemptRecord(exercise_id: str, outcome: str, first_attempt: bool, elapsed: float, hint_count: int)` - frozen dataclass.
  - `ProgressStore.open(path: Path) -> ProgressStore` - opens or creates the DB, recovering a corrupt file.
  - `ProgressStore.record(attempt: AttemptRecord) -> None`
  - `ProgressStore.all_attempts() -> list[AttemptRecord]` - test-facing read-back.
  - `ProgressStore.close() -> None`
  - `SCHEMA_VERSION: int = 1`
  - `CorruptDatabaseError(path, moved_to)`

- [ ] **Step 1: Failing test - record and read back a row**
```python
def test_record_persists_an_attempt(tmp_path):
    store = ProgressStore.open(tmp_path / "p.db")
    store.record(AttemptRecord("finding-things.find-by-name", "pass", True, 4.2, 0))
    rows = store.all_attempts()
    store.close()
    assert rows == [AttemptRecord("finding-things.find-by-name", "pass", True, 4.2, 0)]
```
- [ ] **Step 2: Run, expect ImportError/fail.** `uv run pytest tests/test_progress.py -q`
- [ ] **Step 3: Implement** `AttemptRecord`, and `ProgressStore` backed by `sqlite3` with a table `attempts(exercise_id TEXT, outcome TEXT, first_attempt INTEGER, elapsed REAL, hint_count INTEGER)` and `PRAGMA user_version = SCHEMA_VERSION` set on create. `open` connects, reads `user_version`, creates the table if version is 0.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Failing test - schema version is stamped**
```python
def test_open_stamps_schema_version(tmp_path):
    ProgressStore.open(tmp_path / "p.db").close()
    con = sqlite3.connect(tmp_path / "p.db")
    assert con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
```
- [ ] **Step 6: Run (fails if version unset), implement stamping, run PASS.**
- [ ] **Step 7: Failing test - corrupt DB is moved aside and recreated**
```python
def test_corrupt_database_is_recovered(tmp_path):
    db = tmp_path / "p.db"
    db.write_bytes(b"this is not a sqlite database")
    store = ProgressStore.open(db)          # must not raise
    store.record(AttemptRecord("x", "pass", True, 1.0, 0))
    assert store.all_attempts()[0].exercise_id == "x"
    store.close()
    moved = list(tmp_path.glob("p.db.corrupt-*"))
    assert len(moved) == 1
```
- [ ] **Step 8: Run, then implement recovery.** On `open`, run a cheap integrity probe (`PRAGMA schema_version` inside a `try`); on `sqlite3.DatabaseError`, rename the file to `p.db.corrupt-<monotonic-stamp>` (stamp injected via a `now` param defaulting to `time.time`, since `Date.now`-style calls must be deterministic in tests - accept a `clock` argument) and create fresh. Run PASS.
- [ ] **Step 9: Commit** `feat: add SQLite progress store with corrupt-db recovery`.

---

## Task 2: Banner

**Files:**
- Create: `terminal_teacher/ui/banner.py`
- Test: `tests/test_progress.py` is Task 1; add `tests/test_ui_banner.py`

> Note: banner and pages tests are unit tests with no PTY. `test_ui_banner.py` / `test_ui_pages.py` are not in the issue's named test files; they are permitted because banner.py and pages.py are in scope and need tests. If the reviewer prefers, fold them into `test_session_e2e.py` as pure-function tests.

**Interfaces:**
- Produces: `render_banner(cols: int) -> str`, `BANNER_MIN_COLS: int`.

- [ ] **Step 1: Failing test**
```python
def test_banner_falls_back_when_narrow():
    art = render_banner(cols=200)
    compact = render_banner(cols=10)
    assert "\n" in art and art != compact
    assert compact == "Terminal Teacher"
    assert max(len(line) for line in art.splitlines()) <= 200
```
- [ ] **Step 2: Run fail. Step 3: Implement** a hand-authored multi-line ASCII "Terminal Teacher" constant; `render_banner` returns it when `cols >= BANNER_MIN_COLS` (the art's widest line), else the compact string. **Step 4: Run PASS. Step 5: Commit.**

---

## Task 3: Pages

**Files:**
- Create: `terminal_teacher/ui/pages.py`
- Test: `tests/test_ui_pages.py`

**Interfaces:**
- Produces:
  - `render_concept(lesson) -> str`
  - `render_hint(hints: tuple[str, ...], index: int) -> str` (index past the end yields a "no more hints" line)
  - `render_verdict(*, outcome: str, learner_command: str, idiomatic: str) -> str`
  - `render_excluded_lessons(excluded: list[tuple[str, list[str]]]) -> str` (lesson id, missing binaries)

- [ ] **Step 1: Failing tests** asserting each function's output contains the salient text, e.g.:
```python
def test_verdict_shows_command_and_idiomatic():
    out = render_verdict(outcome="pass", learner_command="fd -e md . reports",
                         idiomatic="find reports -name '*.md'")
    assert "fd -e md . reports" in out
    assert "find reports -name '*.md'" in out

def test_hint_past_end_says_no_more():
    assert "no more hints" in render_hint(("a", "b"), 2).lower()
```
- [ ] **Step 2-4: Implement** with `rich` (render to a string via `rich.console.Console(file=io.StringIO)` or `rich.text`), keeping each function pure (input -> string). When `learner_command != idiomatic`, the verdict contrasts them with a one-line rationale. **Step 5: Commit.**

---

## Task 4: Shell control functions

**Files:**
- Modify: `terminal_teacher/shell/hooks.py` (`_HOOK_FUNCTIONS_TEMPLATE`)
- Test: `tests/test_shell_control_functions.py`

**Interfaces:**
- Consumes: existing `build_minimal_zshrc(fifo_path)`, `build_wrapper_zshrc(real_zshrc, fifo_path)`.
- Produces: the generated rc now defines `hint`, `skip`, `done` as functions returning 0.

- [ ] **Step 1: Failing test**
```python
def test_control_functions_are_defined_in_generated_rc(tmp_path):
    rc = build_minimal_zshrc(fifo_path=tmp_path / "f")
    for name in ("hint", "skip", "done"):
        assert f"{name}() {{" in rc
```
- [ ] **Step 2: Run fail. Step 3: Implement** - append to `_HOOK_FUNCTIONS_TEMPLATE`, before the `add-zsh-hook` lines, three no-op functions, e.g. `hint() {{ : }}`. They run cleanly, so `preexec`/`precmd` report them with exit 0 and no error. **Step 4: Run PASS, and run the full existing `tests/test_shell_pty.py` to confirm no regression. Step 5: Commit.**

---

## Task 5: Session state machine

**Files:**
- Create: `terminal_teacher/session.py`
- Test: extend `tests/test_session_e2e.py` with pure-helper unit tests first (no PTY)

**Interfaces:**
- Consumes: `Curriculum`, `Lesson`, `Exercise` (curriculum); `build_sandbox`, `teardown_sandbox` (sandbox); `Attempt`, `OutputMatchVerifier`, `Outcome as VerifyOutcome`, `Verdict` (verify); `PtySession`, `CommandReport` (shell); `TerminalGuard`, `StatusLine` (ui); `ProgressStore`, `AttemptRecord` (progress).
- Produces:
  - `CONTROL_COMMANDS = frozenset({"hint", "skip", "done"})`
  - `relative_cwd(report_cwd: str, sandbox_root: Path) -> str` - report's absolute cwd made relative to the sandbox root, or `"."`.
  - `class SessionOutcome(enum.Enum): PASS, FAIL, ABANDONED`
  - `run_session(*, curriculum, store, terminal, verifier, stdin_fd, stdout_fd, real_zshrc, clock=time.monotonic) -> None`

- [ ] **Step 1: Failing unit test for `relative_cwd`**
```python
def test_relative_cwd_maps_into_sandbox(tmp_path):
    assert relative_cwd(str(tmp_path / "reports"), tmp_path) == "reports"
    assert relative_cwd(str(tmp_path), tmp_path) == "."
```
- [ ] **Step 2: Run fail. Step 3: Implement `relative_cwd`** using `os.path.relpath` guarded so a cwd outside the root returns `"."`. **Step 4: PASS.**
- [ ] **Step 5: Failing unit test - lesson requirement filtering**
```python
def test_available_lessons_excludes_missing_binaries(monkeypatch):
    monkeypatch.setattr(session.shutil, "which", lambda b: None if b == "fd" else "/bin/x")
    kept, excluded = partition_lessons([lesson_requiring(["find", "fd"])])
    assert kept == [] and excluded[0][1] == ["fd"]
```
- [ ] **Step 6: Run fail. Step 7: Implement `partition_lessons(lessons) -> (kept, excluded)`** using `shutil.which`. **Step 8: PASS. Commit** `feat: session helpers - cwd mapping and requirement filtering`.
- [ ] **Step 9: Implement the run loop.** `run_session` orchestrates, per the design:
  - print banner once (via injected stdout), then `render_excluded_lessons` for excluded lessons.
  - for each kept lesson: `render_concept`, wait one keypress on `stdin_fd`, then per exercise:
    - `build_sandbox(exercise.recipe)`; `finally: teardown_sandbox`.
    - `StatusLine` set to the task; `PtySession(cwd=sandbox, real_zshrc=real_zshrc, stdout_fd=stdout_fd)`; `start(rows, cols)` from `terminal`.
    - loop: forward `os.read(stdin_fd)` to `session.send`; `for report in session.poll_reports(): handle(report)`; break on exercise end or child exit.
    - `handle` dispatches control commands and otherwise grades via `verifier.verify(Attempt(report.command, cwd=relative_cwd(...)), exercise)`, updating first-attempt and hint-count state, and mapping the verdict to a `SessionOutcome`.
    - on end: `render_verdict`; `store.record(AttemptRecord(...))`.
  The loop's control flow is proven by Task 7's E2E test; keep pure decision logic (outcome mapping, first-attempt) in small helpers unit-tested here where practical.
- [ ] **Step 10: Commit** `feat: session run loop`.

---

## Task 6: CLI entry point

**Files:**
- Create: `terminal_teacher/__main__.py`
- Test: covered by Task 7 (end-to-end) plus a `--repair` unit test in `tests/test_session_e2e.py`

**Interfaces:**
- Consumes: `run_session`, `ProgressStore`, `load_curriculum`, `render_banner`, `TerminalGuard`, `restore_terminal_escapes`.
- Produces: `main(argv: list[str] | None = None) -> int`.

- [ ] **Step 1: Failing test - `--repair` restores and exits without a session**
```python
def test_repair_emits_restore_and_returns_zero(capfdbinary):
    rc = main(["--repair"])
    assert rc == 0
    # restore escape sequences were written to stdout
```
- [ ] **Step 2: Run fail. Step 3: Implement `main`** - `argparse` with `--repair` and an optional `--db` path (default under a user data dir, e.g. `Path.home() / ".terminal-teacher" / "progress.db"`); `--repair` calls `restore_terminal_escapes` and returns 0; otherwise load curriculum, open store, enter `TerminalGuard`, call `run_session`, return 0. `python -m terminal_teacher` and the `terminal-teacher` script both reach `main`. Add the `[project.scripts]` entry `terminal-teacher = "terminal_teacher.__main__:main"` - note this edits `pyproject.toml`, allowed as the entry-point wiring for this task. **Step 4: PASS. Step 5: Commit.**

---

## Task 7: End-to-end session under a PTY

**Files:**
- Test: `tests/test_session_e2e.py`

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Write the E2E test.** Build a tiny in-memory curriculum: one lesson (`requires=["find"]`), one exercise on a small recipe whose reference solution is a simple command (e.g. `find . -type f` over two seeded files). Open an outer PTY (`os.openpty`); `fork`; in the child, `os.login_tty(slave)` and call `run_session` with `stdin_fd`/`stdout_fd` on the slave, an injected empty `real_zshrc` (a temp file), a temp `ProgressStore`, and a real `OutputMatchVerifier`. From the parent, write to the master: one key (concept advance), then `"find . -type f\n"`, then `"done\n"`. Wait for the child to exit with a bounded `waitpid` loop (never on output). Then open the store and assert one row: `exercise_id`, `outcome == "pass"`, `first_attempt is True`, `hint_count == 0`, `elapsed >= 0`.
- [ ] **Step 2: Run, expect fail; implement any wiring gaps in `run_session`/`__main__` until it passes.** Expected: PASS. Synchronise only on process exit and hook reports.
- [ ] **Step 3: Run the full suite** `uv run pytest -q`, then `ruff check .`, `ruff format --check .`, `mypy --strict .`. All clean.
- [ ] **Step 4: Commit** `test: end-to-end session under a PTY records the attempt`.

---

## Self-review notes

- Spec coverage: banner+fallback (T2), concept+keypress (T5), grade-as-arrives + status-line success (T5), hint/skip/done (T4+T5), verdict page (T3+T5), pass-always (T5 via #4 verifier), requires-filtering (T5), SQLite versioned schema (T1), corrupt-db recovery (T1), unexpected-exit=abandoned (T5), E2E asserts the row (T7). All acceptance criteria mapped.
- Determinism: clocks injected (`clock`, corrupt-stamp `now`); no `sleep` sync; empty `real_zshrc` injected in the E2E for hermeticity.
- Open follow-up (not this plan): per-exercise idiomatic rationale text.
