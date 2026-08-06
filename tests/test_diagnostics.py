"""Tests for the opt-in diagnostic logger."""

from __future__ import annotations

from pathlib import Path

import pytest

from terminal_teacher import diagnostics


def test_describe_input_reports_count_and_control_bytes_only() -> None:
    summary = diagnostics.describe_input(b"ls\x04\r")
    assert "4 bytes" in summary
    assert "0x04" in summary  # the EOT control byte is surfaced
    assert "ls" not in summary  # the typed content is never recorded


def test_describe_status_distinguishes_exit_from_signal() -> None:
    assert "exited code=0" in diagnostics.describe_status(0)
    assert "signal=9" in diagnostics.describe_status(9)


def test_log_writes_a_line_when_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_path = tmp_path / "debug.log"
    monkeypatch.setattr(diagnostics, "_PATH", str(log_path))
    diagnostics.log("session start")
    assert "session start" in log_path.read_text()


def test_log_is_silent_when_disabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(diagnostics, "_PATH", None)
    diagnostics.log("nothing")
    assert diagnostics.enabled() is False
    assert not list(tmp_path.iterdir())
