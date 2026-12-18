from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from progressive_memory.codec import YamlFrontmatterCodec
from progressive_memory.models import MemoryScope
from progressive_memory.provider import ProgressiveMemoryProvider
from progressive_memory.store import FileMemoryStore
from tests.support import ProviderFactory


@pytest.fixture
def store(tmp_path: Path) -> FileMemoryStore:
    roots = {MemoryScope.USER: tmp_path / "user", MemoryScope.SHARED: tmp_path / "shared"}
    return FileMemoryStore(roots, YamlFrontmatterCodec())


@pytest.fixture
def hermes_home(tmp_path: Path) -> Path:
    home = tmp_path / "hermes-home"
    home.mkdir()
    return home


@pytest.fixture
def make_provider(hermes_home: Path) -> ProviderFactory:
    def factory(session_id: str = "session", **overrides: Any) -> ProgressiveMemoryProvider:
        kwargs: dict[str, Any] = {
            "hermes_home": str(hermes_home),
            "platform": "telegram",
            "user_id": "42",
            **overrides,
        }
        provider = ProgressiveMemoryProvider()
        provider.initialize(session_id, **kwargs)
        return provider

    return factory
