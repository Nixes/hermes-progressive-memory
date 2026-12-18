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

DirectorySignature = tuple[tuple[str, int, int], ...]


class WriteOutcome(StrEnum):
    CREATED = "created"
    UPDATED = "updated"


class MemoryStore(Protocol):
    def list_headers(self) -> list[MemoryHeader]: ...

    def read(self, name: str) -> MemoryRecord | None: ...

    def write(self, record: MemoryRecord) -> WriteOutcome: ...

    def delete(self, name: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class _CachedListing:
    signature: DirectorySignature
    headers: list[MemoryHeader]


class FileMemoryStore:
    def __init__(self, root: Path, codec: MemoryCodec) -> None:
        self._root = root
        self._codec = codec
        self._cache: _CachedListing | None = None
        self._lock = threading.Lock()
        root.mkdir(parents=True, exist_ok=True)

    def list_headers(self) -> list[MemoryHeader]:
        signature = self._signature()
        with self._lock:
            cached = self._cache
            if cached is not None and cached.signature == signature:
                return list(cached.headers)
        headers = [record.header for record in self._read_all()]
        with self._lock:
            self._cache = _CachedListing(signature=signature, headers=headers)
        return list(headers)

    def read(self, name: str) -> MemoryRecord | None:
        path = self._path(name)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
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

    def _read_all(self) -> list[MemoryRecord]:
        records: list[MemoryRecord] = []
        for path in sorted(self._root.glob(f"*{_SUFFIX}")):
            try:
                name = validate_name(path.stem)
                records.append(self._decode(path, name, path.read_text(encoding="utf-8")))
            except (OSError, InvalidMemoryError) as error:
                logger.warning("Skipping unreadable memory file %s: %s", path, error)
        return records

    def _signature(self) -> DirectorySignature:
        """Cheap change detector: one stat per file, catches hand edits as well as tool writes."""
        entries: list[tuple[str, int, int]] = []
        with os.scandir(self._root) as iterator:
            for entry in iterator:
                if entry.is_file() and entry.name.endswith(_SUFFIX):
                    stat = entry.stat()
                    entries.append((entry.name, stat.st_mtime_ns, stat.st_size))
        return tuple(sorted(entries))
