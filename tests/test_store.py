from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from progressive_memory.codec import YamlFrontmatterCodec
from progressive_memory.models import InvalidMemoryError, MemoryKey, MemoryRecord, MemoryScope
from progressive_memory.store import FileMemoryStore, WriteOutcome
from tests.support import record

USER_KEY = MemoryKey(MemoryScope.USER, "a-memory")


class CountingCodec(YamlFrontmatterCodec):
    def __init__(self) -> None:
        self.decodes = 0

    def decode(self, text: str, scope: MemoryScope) -> MemoryRecord:
        self.decodes += 1
        return super().decode(text, scope)


def test_creates_scope_directories(tmp_path: Path) -> None:
    FileMemoryStore({MemoryScope.USER: tmp_path / "a" / "b"}, YamlFrontmatterCodec())
    assert (tmp_path / "a" / "b").is_dir()


def test_write_creates_then_updates(store: FileMemoryStore) -> None:
    assert store.write(record()) is WriteOutcome.CREATED
    assert store.write(record(body="Changed")) is WriteOutcome.UPDATED
    stored = store.read(USER_KEY)
    assert stored is not None
    assert stored.body == "Changed"


def test_read_returns_none_when_missing(store: FileMemoryStore) -> None:
    assert store.read(USER_KEY) is None


def test_delete_reports_whether_a_file_was_removed(store: FileMemoryStore) -> None:
    store.write(record())
    assert store.delete(USER_KEY) is True
    assert store.delete(USER_KEY) is False
    assert store.read(USER_KEY) is None


def test_scopes_are_separate(store: FileMemoryStore) -> None:
    store.write(record("only-shared", scope=MemoryScope.SHARED))
    assert store.list_headers(MemoryScope.USER) == []
    assert [h.key.name for h in store.list_headers(MemoryScope.SHARED)] == ["only-shared"]


def test_list_headers_is_sorted_by_name(store: FileMemoryStore) -> None:
    for name in ("charlie", "alpha", "bravo"):
        store.write(record(name))
    assert [h.key.name for h in store.list_headers(MemoryScope.USER)] == ["alpha", "bravo", "charlie"]


def test_listing_is_cached_until_a_file_changes(tmp_path: Path) -> None:
    codec = CountingCodec()
    store = FileMemoryStore({MemoryScope.USER: tmp_path}, codec)
    store.write(record())
    store.list_headers(MemoryScope.USER)
    store.list_headers(MemoryScope.USER)
    assert codec.decodes == 1
    store.write(record("another"))
    store.list_headers(MemoryScope.USER)
    assert codec.decodes == 3


def test_listing_detects_hand_edits(store: FileMemoryStore, tmp_path: Path) -> None:
    store.write(record())
    assert store.list_headers(MemoryScope.USER)[0].description == "A description"
    path = tmp_path / "user" / "a-memory.md"
    path.write_text(path.read_text(encoding="utf-8").replace("A description", "Edited by hand"), "utf-8")
    assert store.list_headers(MemoryScope.USER)[0].description == "Edited by hand"


def test_list_headers_returns_a_copy(store: FileMemoryStore) -> None:
    store.write(record())
    store.list_headers(MemoryScope.USER).clear()
    assert len(store.list_headers(MemoryScope.USER)) == 1


def test_listing_skips_corrupt_files(
    store: FileMemoryStore, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store.write(record())
    (tmp_path / "user" / "broken.md").write_text("no frontmatter", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        headers = store.list_headers(MemoryScope.USER)
    assert [h.key.name for h in headers] == ["a-memory"]
    assert "broken.md" in caplog.text


def test_listing_ignores_other_entries(store: FileMemoryStore, tmp_path: Path) -> None:
    store.write(record())
    root = tmp_path / "user"
    (root / ".tmp-123.partial").write_text("half written", encoding="utf-8")
    (root / "notes.txt").write_text("not a memory", encoding="utf-8")
    (root / "directory.md").mkdir()
    assert [h.key.name for h in store.list_headers(MemoryScope.USER)] == ["a-memory"]


def test_invalid_names_never_reach_the_filesystem(store: FileMemoryStore) -> None:
    with pytest.raises(InvalidMemoryError):
        store.read(MemoryKey(MemoryScope.USER, "../escape"))


def test_failed_write_keeps_the_old_file_and_cleans_up(
    store: FileMemoryStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.write(record(body="Original"))

    def fail(src: str, dst: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        store.write(record(body="Replacement"))
    monkeypatch.undo()
    stored = store.read(USER_KEY)
    assert stored is not None
    assert stored.body == "Original"
    assert sorted(p.name for p in (tmp_path / "user").iterdir()) == ["a-memory.md"]
