"""Tests for the SQLite progress store.

Every assertion goes through the public store (`ProgressStore.open`, `record`,
`all_attempts`, `close`), never against the SQL directly, except where a test
deliberately inspects the on-disk schema version to prove it was stamped.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from terminal_teacher.progress import SCHEMA_VERSION, AttemptRecord, ProgressStore


def test_record_persists_an_attempt(tmp_path: Path) -> None:
    store = ProgressStore.open(tmp_path / "p.db")
    record = AttemptRecord("finding-things.find-by-name", "pass", True, 4.2, 0)
    store.record(record)
    rows = store.all_attempts()
    store.close()
    assert rows == [record]


def test_open_stamps_schema_version(tmp_path: Path) -> None:
    ProgressStore.open(tmp_path / "p.db").close()
    con = sqlite3.connect(tmp_path / "p.db")
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        con.close()


def test_all_attempts_returns_rows_in_insertion_order(tmp_path: Path) -> None:
    store = ProgressStore.open(tmp_path / "p.db")
    first = AttemptRecord("ex.a", "pass", True, 1.0, 0)
    second = AttemptRecord("ex.b", "fail", False, 2.0, 3)
    store.record(first)
    store.record(second)
    assert store.all_attempts() == [first, second]
    store.close()


def test_a_fresh_store_has_no_recovery(tmp_path: Path) -> None:
    store = ProgressStore.open(tmp_path / "p.db")
    assert store.recovered_from is None
    store.close()


def test_corrupt_database_is_moved_aside_and_recreated(tmp_path: Path) -> None:
    db = tmp_path / "p.db"
    db.write_bytes(b"this is not a sqlite database at all")

    store = ProgressStore.open(db, clock=lambda: 1234.0)
    store.record(AttemptRecord("x", "pass", True, 1.0, 0))
    rows = store.all_attempts()
    recovered = store.recovered_from
    store.close()

    assert rows[0].exercise_id == "x"
    assert recovered is not None
    moved = list(tmp_path.glob("p.db.corrupt-*"))
    assert len(moved) == 1
    assert moved[0].read_bytes() == b"this is not a sqlite database at all"


def test_an_empty_file_is_not_treated_as_corrupt(tmp_path: Path) -> None:
    db = tmp_path / "p.db"
    db.touch()
    store = ProgressStore.open(db)
    assert store.recovered_from is None
    store.close()
    assert not list(tmp_path.glob("p.db.corrupt-*"))
