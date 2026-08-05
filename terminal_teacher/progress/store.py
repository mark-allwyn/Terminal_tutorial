"""A small SQLite store for graded attempts.

One row per attempt: the exercise id, the outcome, whether it was a
first-attempt solve, how long it took, and how many hints were shown. The
schema is versioned with `PRAGMA user_version` so a later version can migrate
rather than guess.

A file that does not open as a SQLite database - a truncated write, an
unrelated file at the path, a genuinely corrupt one - is moved aside with a
timestamp suffix and a fresh database is created in its place, so a bad file
never crashes startup. The path it was moved to is exposed on `recovered_from`
so the caller can tell the learner their history was reset, rather than
failing silently or loudly.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

#: Current schema version, stamped into `PRAGMA user_version` on create.
SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class AttemptRecord:
    """One graded attempt, as persisted."""

    exercise_id: str
    outcome: str
    first_attempt: bool
    elapsed: float
    hint_count: int


class ProgressStore:
    """A connection to the attempts database.

    Use `ProgressStore.open` rather than the constructor: `open` is where a
    corrupt file is recovered and the schema is ensured.
    """

    def __init__(self, connection: sqlite3.Connection, recovered_from: Path | None) -> None:
        self._connection = connection
        #: The path a corrupt database was moved to, or None if the file
        #: opened cleanly. Read by startup to message the learner.
        self.recovered_from = recovered_from

    @classmethod
    def open(cls, path: str | Path, *, clock: Callable[[], float] = time.time) -> ProgressStore:
        """Open the store at `path`, recovering a corrupt file if needed.

        `clock` supplies the timestamp used in the moved-aside filename, so a
        test can pin it rather than reading wall time.
        """
        path = Path(path)
        recovered_from: Path | None = None
        if path.exists() and not _is_valid_database(path):
            recovered_from = _move_aside(path, clock)

        connection = sqlite3.connect(path)
        _ensure_schema(connection)
        return cls(connection, recovered_from)

    def record(self, attempt: AttemptRecord) -> None:
        """Persist one attempt."""
        self._connection.execute(
            "INSERT INTO attempts (exercise_id, outcome, first_attempt, elapsed, hint_count) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                attempt.exercise_id,
                attempt.outcome,
                int(attempt.first_attempt),
                attempt.elapsed,
                attempt.hint_count,
            ),
        )
        self._connection.commit()

    def all_attempts(self) -> list[AttemptRecord]:
        """Return every recorded attempt, in insertion order."""
        rows = self._connection.execute(
            "SELECT exercise_id, outcome, first_attempt, elapsed, hint_count "
            "FROM attempts ORDER BY rowid"
        ).fetchall()
        return [
            AttemptRecord(
                exercise_id=exercise_id,
                outcome=outcome,
                first_attempt=bool(first_attempt),
                elapsed=elapsed,
                hint_count=hint_count,
            )
            for exercise_id, outcome, first_attempt, elapsed, hint_count in rows
        ]

    def close(self) -> None:
        """Close the underlying connection."""
        self._connection.close()


def _is_valid_database(path: Path) -> bool:
    """True if `path` opens and reads as a SQLite database.

    An empty file is a valid, brand-new database as far as SQLite is
    concerned, so it passes here and is populated with the schema on open.
    A file with a bad header raises `DatabaseError` on the first statement,
    which is what marks it corrupt.
    """
    probe = sqlite3.connect(path)
    try:
        probe.execute("PRAGMA schema_version").fetchone()
        return True
    except sqlite3.DatabaseError:
        return False
    finally:
        probe.close()


def _move_aside(path: Path, clock: Callable[[], float]) -> Path:
    target = path.with_name(f"{path.name}.corrupt-{int(clock())}")
    path.rename(target)
    return target


def _ensure_schema(connection: sqlite3.Connection) -> None:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    connection.execute(
        "CREATE TABLE IF NOT EXISTS attempts ("
        "  exercise_id TEXT NOT NULL,"
        "  outcome TEXT NOT NULL,"
        "  first_attempt INTEGER NOT NULL,"
        "  elapsed REAL NOT NULL,"
        "  hint_count INTEGER NOT NULL"
        ")"
    )
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    connection.commit()
