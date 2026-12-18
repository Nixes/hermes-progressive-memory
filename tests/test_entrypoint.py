"""Checks that the repository root works as a Hermes directory plugin."""

from __future__ import annotations

import importlib.util
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

from ruamel.yaml import YAML

from progressive_memory.provider import PROVIDER_NAME
from progressive_memory.tools import TOOL_SCHEMAS

ROOT = Path(__file__).resolve().parent.parent


class Collector:
    def __init__(self) -> None:
        self.providers: list[Any] = []

    def register_memory_provider(self, provider: Any) -> None:
        self.providers.append(provider)


def _load_root_as_hermes_does(module_name: str = "hermes_user_plugin_under_test") -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        module_name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[module_name]
        raise
    return module


def test_register_returns_a_new_provider_each_load() -> None:
    module = _load_root_as_hermes_does()
    collector = Collector()
    module.register(collector)
    module.register(collector)
    first, second = collector.providers
    assert first is not second
    assert first.name == PROVIDER_NAME
    assert type(first).__name__ == "ProgressiveMemoryProvider"


def test_root_init_passes_hermes_discovery_heuristic() -> None:
    # Hermes scans the first 8 KB of __init__.py for one of these strings before importing.
    head = (ROOT / "__init__.py").read_text(encoding="utf-8")[:8192]
    assert "register_memory_provider" in head or "MemoryProvider" in head


def test_manifest_matches_the_provider() -> None:
    manifest = YAML(typ="safe", pure=True).load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    assert manifest["name"] == PROVIDER_NAME
    assert manifest["provides_tools"] == [schema["name"] for schema in TOOL_SCHEMAS]


def test_pyproject_declares_nothing_for_hermes_to_install() -> None:
    # Any of these makes Hermes ask for dependency consent at install time.
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["dependencies"] == []
    assert "optional-dependencies" not in pyproject["project"]
    assert "build-system" not in pyproject
    assert "dependency-groups" not in pyproject
