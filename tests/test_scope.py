from __future__ import annotations

import re
from pathlib import Path

import pytest

from progressive_memory.models import MemoryScope
from progressive_memory.scope import DATA_DIR_NAME, LOCAL_USER_KEY, SessionIdentity, scope_roots


@pytest.mark.parametrize("user_id", [None, ""])
def test_sessions_without_a_user_share_the_local_directory(user_id: str | None) -> None:
    assert SessionIdentity("cli", user_id).user_key() == LOCAL_USER_KEY


def test_user_key_is_stable() -> None:
    assert SessionIdentity("telegram", "42").user_key() == SessionIdentity("telegram", "42").user_key()


def test_user_key_differs_by_platform_and_user() -> None:
    keys = {
        SessionIdentity("telegram", "42").user_key(),
        SessionIdentity("discord", "42").user_key(),
        SessionIdentity("telegram", "43").user_key(),
    }
    assert len(keys) == 3


@pytest.mark.parametrize("user_id", ["../../etc", "User Name <x@y>", "日本語", "x" * 500])
def test_user_key_is_filesystem_safe(user_id: str) -> None:
    key = SessionIdentity("telegram", user_id).user_key()
    assert re.fullmatch(r"[a-z0-9-]+", key)
    assert len(key) <= 40 + 1 + 12


def test_user_key_keeps_distinct_ids_distinct_after_sanitising() -> None:
    assert SessionIdentity("t", "A.B").user_key() != SessionIdentity("t", "a-b").user_key()


def test_scope_roots_layout(tmp_path: Path) -> None:
    identity = SessionIdentity("telegram", "42")
    roots = scope_roots(tmp_path, identity)
    assert roots[MemoryScope.SHARED] == tmp_path / DATA_DIR_NAME / "shared"
    assert roots[MemoryScope.USER] == tmp_path / DATA_DIR_NAME / "users" / identity.user_key()
