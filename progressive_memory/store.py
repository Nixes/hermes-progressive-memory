"""File-backed memory storage: one markdown file per memory, all in one directory.

The index is derived from the files' frontmatter rather than kept in a separate index file, so the
index cannot drift from the files and concurrent sessions cannot corrupt it. A memory's name is its
file name; the ``name`` in the frontmatter is informational and a mismatch is corrected on read.
Writes are atomic; concurrent writers to the same memory are last-writer-wins.
"""

from __future__ import annotations

import dataclasses
import logging
import os
import threading
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from .codec import MemoryCodec
from .fileio import atomic_write_text
from .models import InvalidMemoryError, MemoryHeader, MemoryRecord, validate_name

logger = logging.getLogger(__name__)

_SUFFIX = ".md"

FileSignature = tuple[int, int, int]
"""(mtime_ns, size, inode): a file is re-read when any of these changes. Atomic writes replace the
file, which changes its inode even when the size and modification time come out the same."""


class WriteOutcome(StrEnum):
    CREATED = "created"
    UPDATED = "updated"


class MemoryStore(Protocol):
    def list_headers(self) -> list[MemoryHeader]: ...

    def read(self, name: str) -> MemoryRecord | None: ...

    def write(self, record: MemoryRecord) -> WriteOutcome: ...

    def delete(self, name: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class _CachedHeader:
    signature: FileSignature
    header: MemoryHeader | None  # None: the file is unreadable as a memory; it was logged once


class HeaderCache:
    """Parsed headers per directory and file, shared by every store in the process.

    The gateway builds a fresh provider, and so a fresh store, for each turn; a cache held by the
    store would be cold on every turn and each turn would parse every memory file again.
    """

    def __init__(self) -> None:
        self._directories: dict[Path, dict[str, _CachedHeader]] = {}
        self._lock = threading.Lock()

    def entries(self, directory: Path) -> dict[str, _CachedHeader]:
        with self._lock:
            return dict(self._directories.get(directory, {}))

    def replace(self, directory: Path, entries: dict[str, _CachedHeader]) -> None:
        with self._lock:
            self._directories[directory] = entries


SHARED_HEADER_CACHE = HeaderCache()


class FileMemoryStore:
    def __init__(self, root: Path, codec: MemoryCodec, cache: HeaderCache = SHARED_HEADER_CACHE) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self._root = root
        self._cache_key = root.resolve()
        self._codec = codec
        self._cache = cache

    def list_headers(self) -> list[MemoryHeader]:
        """Headers of every valid memory, sorted by name. One stat per file; a file is parsed only
        when it is new or has changed since this process last parsed it."""
        previous = self._cache.entries(self._cache_key)
        current: dict[str, _CachedHeader] = {}
        for file_name, signature in self._scan():
            cached = previous.get(file_name)
            if cached is None or cached.signature != signature:
                cached = _CachedHeader(signature, self._load_header(self._root / file_name))
            current[file_name] = cached
        self._cache.replace(self._cache_key, current)
        return [entry.header for _, entry in sorted(current.items()) if entry.header is not None]

    def read(self, name: str) -> MemoryRecord | None:
        path = self._path(name)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except UnicodeDecodeError as error:
            raise InvalidMemoryError(f"memory {name!r} is not valid UTF-8: {error.reason}") from None
        return self._decode(path, name, text)

    def write(self, record: MemoryRecord) -> WriteOutcome:
        path = self._path(record.header.name)
        outcome = WriteOutcome.UPDATED if path.exists() else WriteOutcome.CREATED
        atomic_write_text(path, self._codec.encode(record))
        return outcome

    def delete(self, name: str) -> bool:
        try:
            self._path(name).unlink()
        except FileNotFoundError:
            return False
        return True

    def _path(self, name: str) -> Path:
        # validate_name restricts names to [a-z0-9-], which rules out path traversal.
        return self._root / f"{validate_name(name)}{_SUFFIX}"

    def _decode(self, path: Path, name: str, text: str) -> MemoryRecord:
        record = self._codec.decode(text)
        if record.header.name == name:
            return record
        logger.warning(
            "Memory file %s declares name %r; using the file name %r", path, record.header.name, name
        )
        return dataclasses.replace(record, header=dataclasses.replace(record.header, name=name))

    def _load_header(self, path: Path) -> MemoryHeader | None:
        try:
            name = validate_name(path.stem)
            return self._decode(path, name, path.read_text(encoding="utf-8")).header
        except (OSError, UnicodeDecodeError, InvalidMemoryError) as error:
            logger.warning("Skipping unreadable memory file %s: %s", path, error)
            return None

    def _scan(self) -> list[tuple[str, FileSignature]]:
        """Memory files and their signatures. A file removed during the scan is left out."""
        found: list[tuple[str, FileSignature]] = []
        with os.scandir(self._root) as iterator:
            for entry in iterator:
                if not entry.name.endswith(_SUFFIX):
                    continue
                try:
                    if not entry.is_file():
                        continue
                    stat = entry.stat()
                    # DirEntry.stat() reports no inode on Windows; inode() fetches it there.
                    found.append((entry.name, (stat.st_mtime_ns, stat.st_size, entry.inode())))
                except OSError:
                    continue
        return found
