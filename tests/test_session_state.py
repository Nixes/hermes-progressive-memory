from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from progressive_memory.models import MemoryHeader
from progressive_memory.session_state import (
    FileSessionStateStore,
    InMemorySessionStateStore,
    SessionSnapshot,
    SessionTracker,
)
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
    snapshot = SessionSnapshot(baseline=_headers("a", "b"))
    store.save("agent:main:telegram:dm:42", snapshot)
    assert store.load("agent:main:telegram:dm:42") == snapshot
    assert store.load("another-session") is None


def test_session_ids_map_to_safe_file_names(tmp_path: Path) -> None:
    FileSessionStateStore(tmp_path).save("../../etc/passwd: weird id", SessionSnapshot(baseline={}))
    (only,) = tmp_path.glob("*.json")
    assert only.suffix == ".json"
    assert only.stem.isalnum()


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '{"version": 2}',
        '{"version": 2, "baseline": []}',
        '{"version": 2, "baseline": {"a": "x"}}',
        '{"version": 2, "baseline": {"Bad Name": {"description": "d", "type": "user", '
        '"updated": "2026-01-01"}}}',
        '{"version": 2, "baseline": {"a": {"description": "d", "type": "nope", "updated": "2026-01-01"}}}',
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


@pytest.mark.parametrize("version", [1, 99])
def test_other_format_versions_are_ignored(tmp_path: Path, version: int) -> None:
    store = FileSessionStateStore(tmp_path)
    store.save("s", SessionSnapshot(baseline={}))
    (path,) = tmp_path.glob("*.json")
    path.write_text(json.dumps({"version": version, "baseline": {}, "own_writes": []}), encoding="utf-8")
    assert store.load("s") is None


def _aged_file(path: Path, now: float, age: float) -> Path:
    path.write_text("{}", encoding="utf-8")
    os.utime(path, (now - age, now - age))
    return path


def test_old_state_files_are_pruned_on_first_save(tmp_path: Path) -> None:
    now = 1_000_000_000.0
    old = _aged_file(tmp_path / "old.json", now, 100.0)
    recent = _aged_file(tmp_path / "recent.json", now, 10.0)
    store = FileSessionStateStore(tmp_path, max_age_seconds=50.0, clock=lambda: now)
    store.save("s", SessionSnapshot(baseline={}))
    assert not old.exists()
    assert recent.exists()
    _aged_file(old, now, 100.0)
    store.save("s", SessionSnapshot(baseline={}))
    assert old.exists()  # pruning runs at most once per store instance


def test_pruning_is_throttled_across_instances(tmp_path: Path) -> None:
    clock = [1_000_000_000.0]

    def make() -> FileSessionStateStore:
        return FileSessionStateStore(
            tmp_path, max_age_seconds=50.0, prune_interval_seconds=1000.0, clock=lambda: clock[0]
        )

    make().save("s", SessionSnapshot(baseline={}))
    old = _aged_file(tmp_path / "old.json", clock[0], 100.0)
    make().save("s", SessionSnapshot(baseline={}))
    assert old.exists()  # the last prune was too recent
    clock[0] += 1001.0
    make().save("s", SessionSnapshot(baseline={}))
    assert not old.exists()


def test_an_unusable_prune_marker_skips_pruning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _aged_file(tmp_path / "old.json", 1_000_000_000.0, 100.0)

    def refuse(self: Path, mode: int = 0o666, exist_ok: bool = True) -> None:
        raise PermissionError("read-only")

    monkeypatch.setattr(Path, "touch", refuse)
    FileSessionStateStore(tmp_path, max_age_seconds=1.0).save("s", SessionSnapshot(baseline={}))
    monkeypatch.undo()
    assert old.exists()

    original_stat = Path.stat

    def stat_failing_for_marker(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if self.name == ".last-prune":
            raise PermissionError("denied")
        return original_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", stat_failing_for_marker)
    FileSessionStateStore(tmp_path, max_age_seconds=1.0).save("s", SessionSnapshot(baseline={}))
    monkeypatch.undo()
    assert old.exists()


def test_in_memory_store_round_trips() -> None:
    store = InMemorySessionStateStore()
    assert store.load("s") is None
    snapshot = SessionSnapshot(baseline=_headers("a"))
    store.save("s", snapshot)
    assert store.load("s") == snapshot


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
    store.loaded = SessionSnapshot(baseline=_headers("a", "b"))
    tracker = SessionTracker.resume(store, "s", current=lambda: pytest.fail("not needed"))
    assert store.saved == []
    assert tracker.take_changes(_headers("a", "b")).is_empty()


def test_tracker_resume_without_state_takes_the_current_index() -> None:
    store = RecordingStore()
    tracker = SessionTracker.resume(store, "s", current=lambda: _headers("a"))
    assert store.saved == [("s", SessionSnapshot(baseline=_headers("a")))]
    assert tracker.take_changes(_headers("a")).is_empty()


def test_tracker_own_writes_and_deletes_become_known() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "s", SessionSnapshot(baseline=_headers("gone")))
    written = record("a", description="Mine").header
    tracker.record_write("a", written)
    tracker.record_write("gone", None)
    assert store.saved[-1] == ("s", SessionSnapshot(baseline={"a": written}))
    assert tracker.take_changes({"a": written}).is_empty()
    edited = record("a", description="Edited elsewhere").header
    assert tracker.take_changes({"a": edited}).updated == [edited]


def test_tracker_reports_each_change_once() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "s", SessionSnapshot(baseline=_headers("a")))
    assert [h.name for h in tracker.take_changes(_headers("a", "b")).added] == ["b"]
    assert store.saved == [("s", SessionSnapshot(baseline=_headers("a", "b")))]
    assert tracker.take_changes(_headers("a", "b")).is_empty()
    assert len(store.saved) == 1  # nothing new, nothing saved
    assert tracker.take_changes(_headers("b")).removed == ["a"]


def test_tracker_rebaseline_replaces_what_is_known() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "s", SessionSnapshot(baseline=_headers("a")))
    tracker.rebaseline(_headers("b"))
    assert [h.name for h in tracker.take_changes(_headers("a", "b")).added] == ["a"]


def test_tracker_switch_carries_state_to_a_new_id() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "old", SessionSnapshot(baseline=_headers("a")))
    tracker.switch("new", carry=True, current=lambda: pytest.fail("not needed"))
    assert store.saved == [("new", SessionSnapshot(baseline=_headers("a")))]


def test_tracker_switch_without_carry_takes_the_current_index() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "old", SessionSnapshot(baseline=_headers("a")))
    tracker.switch("other", carry=False, current=lambda: _headers("a", "b"))
    assert store.saved == [("other", SessionSnapshot(baseline=_headers("a", "b")))]


@pytest.mark.parametrize("carry", [True, False])
def test_tracker_switch_adopts_saved_state_without_overwriting_it(carry: bool) -> None:
    store = RecordingStore()
    store.loaded = SessionSnapshot(baseline=_headers("a"))
    tracker = SessionTracker(store, "current", SessionSnapshot(baseline=_headers("a", "b")))
    tracker.switch("resumed", carry=carry, current=lambda: pytest.fail("not needed"))
    assert store.saved == []
    assert [h.name for h in tracker.take_changes(_headers("a", "b")).added] == ["b"]


def test_tracker_switch_to_the_same_id_changes_nothing() -> None:
    store = RecordingStore()
    store.loaded = SessionSnapshot(baseline={})
    tracker = SessionTracker(store, "s", SessionSnapshot(baseline=_headers("a")))
    tracker.switch("s", carry=True, current=lambda: pytest.fail("not needed"))
    assert store.saved == []
    assert tracker.take_changes(_headers("a")).is_empty()


def test_tracker_restart_saves_the_new_baseline_once() -> None:
    store = RecordingStore()
    tracker = SessionTracker(store, "old", SessionSnapshot(baseline={}))
    tracker.restart("new", _headers("a"))
    assert store.saved == [("new", SessionSnapshot(baseline=_headers("a")))]


def test_tracker_survives_save_failures(caplog: pytest.LogCaptureFixture) -> None:
    tracker = SessionTracker(RecordingStore(fail=True), "s", SessionSnapshot(baseline={}))
    with caplog.at_level(logging.WARNING):
        tracker.record_write("a", record("a").header)
    assert "Could not save memory session state" in caplog.text
    assert tracker.take_changes(_headers("a")).is_empty()
