"""File-backed memory storage: one markdown file per memory, one directory per scope.

The index is derived from the files' frontmatter rather than kept in a separate index file, so the
index cannot drift from the files and concurrent sessions cannot corrupt it. Writes are atomic
(temporary file plus ``os.replace``); concurrent writers to the same memory are last-writer-wins.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from .codec import MemoryCodec
from .models import InvalidMemoryError, MemoryHeader, MemoryKey, MemoryRecord, MemoryScope, validate_name

logger = logging.getLogger(__name__)

_SUFFIX = ".md"

DirectorySignature = tuple[tuple[str, int, int], ...]


class WriteOutcome(StrEnum):
    CREATED = "created"
    UPDATED = "updated"


class MemoryStore(Protocol):
    def list_headers(self, scope: MemoryScope) -> list[MemoryHeader]: ...

    def read(self, key: MemoryKey) -> MemoryRecord | None: ...

    def write(self, record: MemoryRecord) -> WriteOutcome: ...

    def delete(self, key: MemoryKey) -> bool: ...


@dataclass(frozen=True, slots=True)
class _CachedListing:
    signature: DirectorySignature
    headers: list[MemoryHeader]


class FileMemoryStore:
    def __init__(self, roots: Mapping[MemoryScope, Path], codec: MemoryCodec) -> None:
        self._roots = dict(roots)
        self._codec = codec
        self._cache: dict[MemoryScope, _CachedListing] = {}
        self._lock = threading.Lock()
        for root in self._roots.values():
            root.mkdir(parents=True, exist_ok=True)

    def list_headers(self, scope: MemoryScope) -> list[MemoryHeader]:
        root = self._roots[scope]
        signature = self._signature(root)
        with self._lock:
            cached = self._cache.get(scope)
            if cached is not None and cached.signature == signature:
                return list(cached.headers)
        headers = [record.header for record in self._read_all(scope, root)]
        with self._lock:
            self._cache[scope] = _CachedListing(signature=signature, headers=headers)
        return list(headers)

    def read(self, key: MemoryKey) -> MemoryRecord | None:
        path = self._path(key)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        return self._codec.decode(text, key.scope)

    def write(self, record: MemoryRecord) -> WriteOutcome:
        path = self._path(record.header.key)
        outcome = WriteOutcome.UPDATED if path.exists() else WriteOutcome.CREATED
        self._atomic_write(path, self._codec.encode(record))
        return outcome

    def delete(self, key: MemoryKey) -> bool:
        try:
            self._path(key).unlink()
        except FileNotFoundError:
            return False
        return True

    def _path(self, key: MemoryKey) -> Path:
        # validate_name restricts names to [a-z0-9-], which rules out path traversal.
        return self._roots[key.scope] / f"{validate_name(key.name)}{_SUFFIX}"

    def _read_all(self, scope: MemoryScope, root: Path) -> list[MemoryRecord]:
        records: list[MemoryRecord] = []
        for path in sorted(root.glob(f"*{_SUFFIX}")):
            try:
                records.append(self._codec.decode(path.read_text(encoding="utf-8"), scope))
            except (OSError, InvalidMemoryError) as error:
                logger.warning("Skipping unreadable memory file %s: %s", path, error)
        return records

    @staticmethod
    def _signature(root: Path) -> DirectorySignature:
        """Cheap change detector: one stat per file, catches hand edits as well as tool writes."""
        entries: list[tuple[str, int, int]] = []
        with os.scandir(root) as iterator:
            for entry in iterator:
                if entry.is_file() and entry.name.endswith(_SUFFIX):
                    stat = entry.stat()
                    entries.append((entry.name, stat.st_mtime_ns, stat.st_size))
        return tuple(sorted(entries))

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        # The temporary suffix must not be _SUFFIX, or a concurrent listing would read a partial file.
        file_descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".partial")
        try:
            with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
