"""Per-conversation state that must outlive a single provider instance.

Hermes builds the system prompt, and with it the memory index, once per conversation, then replays
the stored prompt verbatim. The gateway builds a fresh agent, and so a fresh provider, for each
turn, and any surface does so after a restart. The index the conversation was shown, and the
memories it wrote itself, are therefore persisted per session id, so that ``prefetch`` reports only
what changed since the index was rendered.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from .fileio import atomic_write_text
from .index import IndexChanges, diff
from .models import MemoryHeader, MemoryType, validate_description, validate_name

logger = logging.getLogger(__name__)

_FORMAT_VERSION = 1
DEFAULT_MAX_AGE_SECONDS = 30 * 24 * 60 * 60


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    baseline: dict[str, MemoryHeader]
    own_writes: frozenset[str] = frozenset()


class SessionStateStore(Protocol):
    def load(self, session_id: str) -> SessionSnapshot | None: ...

    def save(self, session_id: str, snapshot: SessionSnapshot) -> None: ...


class FileSessionStateStore:
    """One JSON file per session id, named by its hash. Files untouched for ``max_age_seconds`` are
    pruned the first time this instance saves."""

    def __init__(
        self,
        root: Path,
        *,
        max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._root = root
        self._max_age_seconds = max_age_seconds
        self._clock = clock
        self._pruned = False

    def load(self, session_id: str) -> SessionSnapshot | None:
        path = self._path(session_id)
        try:
            return _decode(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as error:
            logger.warning("Ignoring unreadable session state %s: %s", path, error)
            return None

    def save(self, session_id: str, snapshot: SessionSnapshot) -> None:
        atomic_write_text(self._path(session_id), json.dumps(_encode(snapshot), sort_keys=True))
        if not self._pruned:
            self._pruned = True
            self._prune()

    def _path(self, session_id: str) -> Path:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
        return self._root / f"{digest}.json"

    def _prune(self) -> None:
        cutoff = self._clock() - self._max_age_seconds
        for path in self._root.glob("*.json"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError as error:
                logger.debug("Could not prune session state %s: %s", path, error)


def _encode(snapshot: SessionSnapshot) -> dict[str, Any]:
    return {
        "version": _FORMAT_VERSION,
        "baseline": {
            name: {
                "description": header.description,
                "type": header.type.value,
                "updated": header.updated.isoformat(),
            }
            for name, header in snapshot.baseline.items()
        },
        "own_writes": sorted(snapshot.own_writes),
    }


def _decode(data: object) -> SessionSnapshot | None:
    """Parse saved state; None for another format version. Raises on malformed content."""
    if not isinstance(data, dict):
        raise TypeError("session state is not an object")
    if data.get("version") != _FORMAT_VERSION:
        return None
    raw_baseline, raw_writes = data["baseline"], data["own_writes"]
    if not isinstance(raw_baseline, dict) or not isinstance(raw_writes, list):
        raise TypeError("session state has the wrong shape")
    baseline: dict[str, MemoryHeader] = {}
    for raw_name, fields in raw_baseline.items():
        if not isinstance(fields, dict):
            raise TypeError(f"session state entry {raw_name!r} is not an object")
        name = validate_name(str(raw_name))
        baseline[name] = MemoryHeader(
            name=name,
            description=validate_description(str(fields["description"])),
            type=MemoryType(fields["type"]),
            updated=date.fromisoformat(str(fields["updated"])),
        )
    return SessionSnapshot(baseline=baseline, own_writes=frozenset(str(name) for name in raw_writes))


class SessionTracker:
    """The index a conversation was shown and the memories it wrote, kept in step with the store."""

    def __init__(self, store: SessionStateStore, session_id: str, snapshot: SessionSnapshot) -> None:
        self._store = store
        self._session_id = session_id
        self._snapshot = snapshot
        self._lock = threading.Lock()

    @classmethod
    def resume(
        cls, store: SessionStateStore, session_id: str, current: Callable[[], dict[str, MemoryHeader]]
    ) -> SessionTracker:
        """Pick up the saved state for ``session_id``. Without one, take the index as it is now:
        this misses changes made before this point but never reports old memories as new."""
        saved = store.load(session_id)
        tracker = cls(store, session_id, saved or SessionSnapshot(baseline=current()))
        if saved is None:
            tracker._save()
        return tracker

    def rebaseline(self, baseline: dict[str, MemoryHeader]) -> None:
        with self._lock:
            self._snapshot = SessionSnapshot(baseline=baseline)
            self._save()

    def record_write(self, name: str) -> None:
        with self._lock:
            if name in self._snapshot.own_writes:
                return
            self._snapshot = SessionSnapshot(
                baseline=self._snapshot.baseline, own_writes=self._snapshot.own_writes | {name}
            )
            self._save()

    def switch(self, new_session_id: str) -> None:
        """Carry the state to a new session id (compression, branching), without resetting it."""
        with self._lock:
            self._session_id = new_session_id
            self._save()

    def changes(self, current: dict[str, MemoryHeader]) -> IndexChanges:
        with self._lock:
            return diff(self._snapshot.baseline, current, ignore=self._snapshot.own_writes)

    def _save(self) -> None:
        try:
            self._store.save(self._session_id, self._snapshot)
        except OSError as error:
            # Losing this only makes change reports less precise; never fail the turn for it.
            logger.warning("Could not save memory session state: %s", error)
