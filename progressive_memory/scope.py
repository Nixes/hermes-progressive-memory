"""Mapping of the session's identity to memory directories."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from .models import MemoryScope

DATA_DIR_NAME = "progressive-memory"
LOCAL_USER_KEY = "local"
_UNSAFE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True, slots=True)
class SessionIdentity:
    platform: str
    user_id: str | None

    def user_key(self) -> str:
        """A stable, filesystem-safe directory name for this user.

        Users are keyed per platform: the same person on two platforms gets two directories,
        because Hermes does not link identities across platforms.
        """
        if not self.user_id:
            return LOCAL_USER_KEY
        raw = f"{self.platform}:{self.user_id}"
        readable = _UNSAFE.sub("-", raw.lower()).strip("-")[:40]
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
        return f"{readable}-{digest}"


def scope_roots(hermes_home: Path, identity: SessionIdentity) -> dict[MemoryScope, Path]:
    base = hermes_home / DATA_DIR_NAME
    return {
        MemoryScope.SHARED: base / "shared",
        MemoryScope.USER: base / "users" / identity.user_key(),
    }
