from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from progressive_memory.models import MemoryHeader
from progressive_memory.session_state import FileSessionStateStore, SessionSnapshot, SessionTracker
from tests.support import record


def _headers(*names: str) -> dict[str, MemoryHeader]:
    return {name: record(name).header for name in names}


class RecordingStore:
    def __init__(self, fail: bool = False) -> None:
        self.saved: list[tuple[str, SessionSnapshot]] = []
        self.loaded: SessionSnapshot | None = None
        self._fail = fail

    def load(self, session_id: str) -> SessionSnapshot | None:
        return self.loaded

    def save(self, session_id: str, snapshot: SessionSnapshot) -> None:
        if self._fail:
            raise OSError("read-only filesystem")
        self.saved.append((session_id, snapshot))


def test_load_missing_returns_none(tmp_path: Path) -> None:
    assert FileSessionStateStore(tmp_path).load("absent") is None


def test_save_then_load_round_trips(tmp_path: Path) -> None:
    store = FileSessionStateStore(tmp_path / "state")
    snapshot = SessionSnapshot(baseline=_headers("a", "b"), own_writes=frozenset({"c"}))
    store.save("agent:main:telegram:dm:42", snapshot)
    assert store.load("agent:main:telegram:dm:42") == snapshot
    assert store.load("another-session") is None


def test_session_ids_map_to_safe_file_names(tmp_path: Path) -> None:
    FileSessionStateStore(tmp_path).save("../../etc/passwd: weird id", SessionSnapshot(baseline={}))
    (only,) = tmp_path.iterdir()
    assert only.suffix == ".json"
    assert only.stem.isalnum()


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '{"version": 1}',
        '{"version": 1, "baseline": [], "own_writes": []}',
        '{"version": 1, "baseline": {"a": "x"}, "own_writes": []}',
        '{"version": 1, "baseline": {"Bad Name": {"description": "d", "type": "user", '
        '"updated": "2026-01-01"}}, "own_writes": []}',
        '{"version": 1, "baseline": {"a": {"description": "d", "type": "nope", '
        '"updated": "2026-01-01"}}, "own_writes": []}',
    ],
)
def test_unreadable_state_is_ignored(tmp_path: Path, content: str, caplog: pytest.LogCaptureFixture) -> None:
    store = FileSessionStateStore(tmp_path)
    store.save("s", SessionSnapshot(baseline={}))
    (path,) = tmp_path.glob("*.json")
    path.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert store.load("s") is None
    assert "Ignoring unreadable session state" in caplog.text


def test_other_format_versions_are_ignored(tmp_path: Path) -> None:
    store = FileSessionStateStore(tmp_path)
    store.save("s", SessionSnapshot(baseline={}))
    (path,) = tmp_path.glob("*.json")
    path.write_text(json.dumps({"version": 99}), encoding="utf-8")
    assert store.load("s") is None


def test_old_state_files_are_pruned_on_first_save(tmp_path: Path) -> None:
    now = 1_000_000_000.0
    old = tmp_path / "old.json"
    recent = tmp_path / "recent.json"
    for path, age in ((old, 100.0), (recent, 10.0)):
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (now - age, now - age))
    store = FileSessionStateStore(tmp_path, max_age_seconds=50.0, clock=lambda: now)
    store.save("s", SessionSnapshot(baseline={}))
    assert not old.exists()
    assert recent.exists()
    old.write_text("{}", encoding="utf-8")
    os.utime(old, (now - 100.0, now - 100.0))
    store.save("s", SessionSnapshot(baseline={}))
    assert old.exists()  # pruning runs once per store instance


def test_pruning_failures_do_not_fail_the_save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = tmp_path / "old.json"
    old.write_text("{}", encoding="utf-8")
    os.utime(old, (0, 0))

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "unlink", refuse)
    FileSessionStateStore(tmp_path, max_age_seconds=1.0).save("s", SessionSnapshot(baseline={}))
    monkeypatch.undo()
    assert old.exists()
    assert len(list(tmp_path.glob("*.json"))) == 2


def test_tracker_resume_uses_saved_state() -> None:
    store = RecordingStore()
    store.loaded = SessionSnapshot(baseline=_headers("a"), own_writes=frozenset({"b"}))
    tracker = SessionTracker.resume(store, "s", current=lambda: pytest.fail("not needed"))
    assert store.saved == []
    assert tracker.changes(_headers("a", "b")).is_empty()


def test_tracker_resume_without_state_takes_the_current_index() -> None:
    store = RecordingStore()
    tracker = SessionTracker.resume(store, "s", current=lambda: _headers("a"))
    assert store.saved == [("s", SessionSnapshot(baseline=_headers("a")))]
    assert tracker.changes(_headers("a")).is_empty()


def test_tracker_records_each_write_once() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "s", SessionSnapshot(baseline={}))
    tracker.record_write("a")
    tracker.record_write("a")
    assert len(store.saved) == 1
    assert tracker.changes(_headers("a")).is_empty()


def test_tracker_rebaseline_clears_own_writes() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "s", SessionSnapshot(baseline={}, own_writes=frozenset({"a"})))
    tracker.rebaseline(_headers("b"))
    assert [h.name for h in tracker.changes(_headers("a", "b")).added] == ["a"]


def test_tracker_switch_saves_under_the_new_id() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "old", SessionSnapshot(baseline=_headers("a")))
    tracker.switch("new")
    assert store.saved == [("new", SessionSnapshot(baseline=_headers("a")))]


def test_tracker_survives_save_failures(caplog: pytest.LogCaptureFixture) -> None:
    tracker = SessionTracker(RecordingStore(fail=True), "s", SessionSnapshot(baseline={}))
    with caplog.at_level(logging.WARNING):
        tracker.record_write("a")
    assert "Could not save memory session state" in caplog.text
    assert tracker.changes(_headers("a")).is_empty()
