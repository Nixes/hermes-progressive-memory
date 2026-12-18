from __future__ import annotations

import logging
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from progressive_memory import store as store_module
from progressive_memory.codec import YamlFrontmatterCodec
from progressive_memory.models import InvalidMemoryError, MemoryRecord
from progressive_memory.store import FileMemoryStore, HeaderCache, WriteOutcome
from tests.support import record


class CountingCodec(YamlFrontmatterCodec):
    def __init__(self) -> None:
        self.decodes = 0

    def decode(self, text: str) -> MemoryRecord:
        self.decodes += 1
        return super().decode(text)


def test_creates_the_directory(tmp_path: Path) -> None:
    FileMemoryStore(tmp_path / "a" / "b", YamlFrontmatterCodec())
    assert (tmp_path / "a" / "b").is_dir()


def test_write_creates_then_updates(store: FileMemoryStore) -> None:
    assert store.write(record()) is WriteOutcome.CREATED
    assert store.write(record(body="Changed")) is WriteOutcome.UPDATED
    stored = store.read("a-memory")
    assert stored is not None
    assert stored.body == "Changed"


def test_read_returns_none_when_missing(store: FileMemoryStore) -> None:
    assert store.read("a-memory") is None


def test_delete_reports_whether_a_file_was_removed(store: FileMemoryStore) -> None:
    store.write(record())
    assert store.delete("a-memory") is True
    assert store.delete("a-memory") is False
    assert store.read("a-memory") is None


def test_list_headers_is_sorted_by_name(store: FileMemoryStore) -> None:
    for name in ("charlie", "alpha", "bravo"):
        store.write(record(name))
    assert [h.name for h in store.list_headers()] == ["alpha", "bravo", "charlie"]


def test_only_new_or_changed_files_are_parsed(tmp_path: Path) -> None:
    codec = CountingCodec()
    store = FileMemoryStore(tmp_path, codec, HeaderCache())
    store.write(record())
    store.list_headers()
    store.list_headers()
    assert codec.decodes == 1
    store.write(record("another"))
    store.list_headers()
    assert codec.decodes == 2
    store.write(record(body="Changed"))
    store.list_headers()
    assert codec.decodes == 3


def test_the_header_cache_outlives_the_store(tmp_path: Path) -> None:
    codec = CountingCodec()
    cache = HeaderCache()
    FileMemoryStore(tmp_path, codec, cache).write(record())
    for _ in range(3):  # the gateway builds a store per turn
        assert [h.name for h in FileMemoryStore(tmp_path, codec, cache).list_headers()] == ["a-memory"]
    assert codec.decodes == 1


def test_stores_share_the_process_cache_by_default(tmp_path: Path) -> None:
    codec = CountingCodec()
    FileMemoryStore(tmp_path, codec).write(record())
    FileMemoryStore(tmp_path, codec).list_headers()
    FileMemoryStore(tmp_path / ".." / tmp_path.name, codec).list_headers()
    assert codec.decodes == 1


def test_a_replaced_file_is_reparsed_even_with_the_same_size_and_time(tmp_path: Path) -> None:
    store = FileMemoryStore(tmp_path, YamlFrontmatterCodec(), HeaderCache())
    store.write(record(description="First version"))
    path = tmp_path / "a-memory.md"
    stat = path.stat()
    assert store.list_headers()[0].description == "First version"
    replacement = tmp_path / "replacement.tmp"
    replacement.write_bytes(path.read_bytes().replace(b"First", b"Other"))
    os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    os.replace(replacement, path)
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns)
    assert store.list_headers()[0].description == "Other version"


def test_deleted_files_leave_the_listing(store: FileMemoryStore) -> None:
    store.write(record())
    store.list_headers()
    store.delete("a-memory")
    assert store.list_headers() == []


def test_unreadable_files_are_parsed_and_logged_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    codec = CountingCodec()
    store = FileMemoryStore(tmp_path, codec, HeaderCache())
    (tmp_path / "broken.md").write_text("no frontmatter", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        store.list_headers()
        store.list_headers()
    assert codec.decodes == 1
    assert caplog.text.count("broken.md") == 1


def test_files_that_are_not_utf8_are_skipped(
    store: FileMemoryStore, memory_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store.write(record())
    (memory_dir / "latin-1.md").write_bytes(b"---\nname: caf\xe9\n---\n")
    with caplog.at_level(logging.WARNING):
        assert [h.name for h in store.list_headers()] == ["a-memory"]
    assert "latin-1.md" in caplog.text
    with pytest.raises(InvalidMemoryError, match="not valid UTF-8"):
        store.read("latin-1")


_REAL_SCANDIR = os.scandir


class VanishingEntry:
    """A directory entry whose file is deleted between listing and stat."""

    name = "vanished.md"

    def is_file(self) -> bool:
        return True

    def stat(self) -> os.stat_result:
        raise FileNotFoundError(self.name)


class ScandirWithVanishingEntry:
    def __init__(self, path: Path) -> None:
        with _REAL_SCANDIR(path) as entries:
            self._entries = [VanishingEntry(), *entries]

    def __enter__(self) -> list[object]:
        return self._entries

    def __exit__(self, *exc_info: object) -> None:
        return None


def test_files_deleted_during_the_scan_are_skipped(
    store: FileMemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.write(record())
    monkeypatch.setattr(store_module, "os", SimpleNamespace(scandir=ScandirWithVanishingEntry))
    assert [h.name for h in store.list_headers()] == ["a-memory"]


def test_listing_detects_hand_edits(store: FileMemoryStore, memory_dir: Path) -> None:
    store.write(record())
    assert store.list_headers()[0].description == "A description"
    path = memory_dir / "a-memory.md"
    path.write_text(path.read_text(encoding="utf-8").replace("A description", "Edited by hand"), "utf-8")
    assert store.list_headers()[0].description == "Edited by hand"


def test_list_headers_returns_a_copy(store: FileMemoryStore) -> None:
    store.write(record())
    store.list_headers().clear()
    assert len(store.list_headers()) == 1


def test_listing_skips_corrupt_files(
    store: FileMemoryStore, memory_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store.write(record())
    (memory_dir / "broken.md").write_text("no frontmatter", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        headers = store.list_headers()
    assert [h.name for h in headers] == ["a-memory"]
    assert "broken.md" in caplog.text


def test_listing_ignores_other_entries(store: FileMemoryStore, memory_dir: Path) -> None:
    store.write(record())
    (memory_dir / ".tmp-123.partial").write_text("half written", encoding="utf-8")
    (memory_dir / "notes.txt").write_text("not a memory", encoding="utf-8")
    (memory_dir / "directory.md").mkdir()
    assert [h.name for h in store.list_headers()] == ["a-memory"]


def test_file_name_is_authoritative(
    store: FileMemoryStore, memory_dir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store.write(record("original"))
    (memory_dir / "original.md").rename(memory_dir / "copied.md")
    with caplog.at_level(logging.WARNING):
        assert [h.name for h in store.list_headers()] == ["copied"]
        stored = store.read("copied")
    assert stored is not None
    assert stored.header.name == "copied"
    assert "declares name 'original'" in caplog.text


def test_files_with_invalid_names_are_skipped(store: FileMemoryStore, memory_dir: Path) -> None:
    store.write(record("valid"))
    (memory_dir / "valid.md").rename(memory_dir / "Not Valid.md")
    assert store.list_headers() == []


def test_invalid_names_never_reach_the_filesystem(store: FileMemoryStore) -> None:
    with pytest.raises(InvalidMemoryError):
        store.read("../escape")


def test_failed_write_keeps_the_old_file_and_cleans_up(
    store: FileMemoryStore, memory_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.write(record(body="Original"))

    def fail(src: str, dst: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        store.write(record(body="Replacement"))
    monkeypatch.undo()
    stored = store.read("a-memory")
    assert stored is not None
    assert stored.body == "Original"
    assert sorted(p.name for p in memory_dir.iterdir()) == ["a-memory.md"]
