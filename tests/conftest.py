from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from progressive_memory.codec import YamlFrontmatterCodec
from progressive_memory.provider import ProgressiveMemoryProvider
from progressive_memory.store import FileMemoryStore
from tests.support import ProviderFactory


@pytest.fixture
def memory_dir(tmp_path: Path) -> Path:
    return tmp_path / "memories"


@pytest.fixture
def store(memory_dir: Path) -> FileMemoryStore:
    return FileMemoryStore(memory_dir, YamlFrontmatterCodec())


@pytest.fixture
def hermes_home(tmp_path: Path) -> Path:
    home = tmp_path / "hermes-home"
    home.mkdir()
    return home


@pytest.fixture
def make_provider(hermes_home: Path) -> ProviderFactory:
    def factory(session_id: str = "session", **overrides: Any) -> ProgressiveMemoryProvider:
        kwargs: dict[str, Any] = {"hermes_home": str(hermes_home), "platform": "cli", **overrides}
        provider = ProgressiveMemoryProvider()
        provider.initialize(session_id, **kwargs)
        return provider

    return factory
