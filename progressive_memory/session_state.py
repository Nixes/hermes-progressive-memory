"""Per-conversation state that must outlive a single provider instance.

Hermes builds the system prompt, and with it the memory index, once per conversation, then replays
the stored prompt verbatim. It also stores the text ``prefetch`` injects into a turn and replays it
on every later turn. What a conversation knows about the index is therefore the index it was shown,
plus its own writes, plus every change already reported to it, and each change needs reporting
only once. The gateway builds a fresh agent, and so a fresh provider, for each turn, and any
surface does so after a restart, so that knowledge is persisted per session id.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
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

_FORMAT_VERSION = 2
DEFAULT_MAX_AGE_SECONDS = 30 * 24 * 60 * 60
DEFAULT_PRUNE_INTERVAL_SECONDS = 24 * 60 * 60
_PRUNE_MARKER = ".last-prune"


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    """The index as the conversation knows it: shown, written by it, or reported to it."""

    baseline: dict[str, MemoryHeader]


class SessionStateStore(Protocol):
    def load(self, session_id: str) -> SessionSnapshot | None: ...

    def save(self, session_id: str, snapshot: SessionSnapshot) -> None: ...


class InMemorySessionStateStore:
    """State that lives only as long as the provider instance: for runs that end with their
    instance (cron, subagents, flushes), so they leave no files behind."""

    def __init__(self) -> None:
        self._snapshots: dict[str, SessionSnapshot] = {}

    def load(self, session_id: str) -> SessionSnapshot | None:
        return self._snapshots.get(session_id)

    def save(self, session_id: str, snapshot: SessionSnapshot) -> None:
        self._snapshots[session_id] = snapshot


class FileSessionStateStore:
    """One JSON file per session id, named by its hash. Files untouched for ``max_age_seconds`` are
    pruned on the first save of an instance, at most once per ``prune_interval_seconds`` across
    instances: the gateway builds an instance per turn, and a full scan per turn is wasted work."""

    def __init__(
        self,
        root: Path,
        *,
        max_age_seconds: float = DEFAULT_MAX_AGE_SECONDS,
        prune_interval_seconds: float = DEFAULT_PRUNE_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._root = root
        self._max_age_seconds = max_age_seconds
        self._prune_interval_seconds = prune_interval_seconds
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
            if self._prune_due():
                self._prune()

    def _path(self, session_id: str) -> Path:
        digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:32]
        return self._root / f"{digest}.json"

    def _prune_due(self) -> bool:
        """Claim the next prune through a marker file's modification time."""
        marker = self._root / _PRUNE_MARKER
        now = self._clock()
        try:
            if now - marker.stat().st_mtime < self._prune_interval_seconds:
                return False
        except FileNotFoundError:
            pass
        except OSError as error:
            logger.debug("Could not check the session state prune marker: %s", error)
            return False
        try:
            marker.touch()
            os.utime(marker, (now, now))
        except OSError as error:
            logger.debug("Could not update the session state prune marker: %s", error)
            return False
        return True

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
    }


def _decode(data: object) -> SessionSnapshot | None:
    """Parse saved state; None for another format version, whose state is then rebuilt from the
    current index. Raises on malformed content."""
    if not isinstance(data, dict):
        raise TypeError("session state is not an object")
    if data.get("version") != _FORMAT_VERSION:
        return None
    raw_baseline = data["baseline"]
    if not isinstance(raw_baseline, dict):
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
    return SessionSnapshot(baseline=baseline)


class SessionTracker:
    """What a conversation knows about the index, kept in step with the store."""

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

    def record_write(self, name: str, header: MemoryHeader | None) -> None:
        """The conversation wrote ``name`` (``header``) or deleted it (None): it knows the result."""
        with self._lock:
            baseline = dict(self._snapshot.baseline)
            if header is None:
                baseline.pop(name, None)
            else:
                baseline[name] = header
            self._snapshot = SessionSnapshot(baseline=baseline)
            self._save()

    def switch(
        self, new_session_id: str, *, carry: bool, current: Callable[[], dict[str, MemoryHeader]]
    ) -> None:
        """Follow the conversation to another session id.

        A saved state for that id always wins: it belongs to a conversation that was shown its own
        index (``/resume`` of a known session). Without one, the state is carried over when the same
        conversation continues under the new id (compression, ``/branch``), or taken from the index
        as it is now when it is another conversation.
        """
        with self._lock:
            if new_session_id == self._session_id:
                return
            saved = self._store.load(new_session_id)
            self._session_id = new_session_id
            if saved is not None:
                self._snapshot = saved
                return
            if not carry:
                self._snapshot = SessionSnapshot(baseline=current())
            self._save()

    def restart(self, new_session_id: str, baseline: dict[str, MemoryHeader]) -> None:
        """Start a new conversation under ``new_session_id`` from ``baseline``."""
        with self._lock:
            self._session_id = new_session_id
            self._snapshot = SessionSnapshot(baseline=baseline)
            self._save()

    def take_changes(self, current: dict[str, MemoryHeader]) -> IndexChanges:
        """Changes the conversation does not know about yet. The caller reports them, so from here
        on the conversation knows ``current``: Hermes keeps the report in the conversation."""
        with self._lock:
            changes = diff(self._snapshot.baseline, current)
            if not changes.is_empty():
                self._snapshot = SessionSnapshot(baseline=dict(current))
                self._save()
            return changes

    def _save(self) -> None:
        try:
            self._store.save(self._session_id, self._snapshot)
        except OSError as error:
            # Losing this only makes change reports less precise; never fail the turn for it.
            logger.warning("Could not save memory session state: %s", error)
