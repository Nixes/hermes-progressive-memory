"""Checks that the repository root works as a Hermes directory plugin."""

from __future__ import annotations

import ast
import importlib.util
import sys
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


def test_root_init_passes_hermes_discovery() -> None:
    # v0.21.x scans the first 8 KB of __init__.py for this text; later releases also accept a
    # parsed ``register_memory_provider(...)`` call. A real call satisfies both.
    source = (ROOT / "__init__.py").read_text(encoding="utf-8")
    assert "register_memory_provider" in source[:8192]
    calls = [
        node.func.attr
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    assert "register_memory_provider" in calls


def test_root_holds_no_other_python_modules() -> None:
    # Hermes executes every top-level *.py file of a plugin directory as a submodule.
    assert sorted(path.name for path in ROOT.glob("*.py")) == ["__init__.py"]


def test_manifest_matches_the_provider() -> None:
    manifest = YAML(typ="safe", pure=True).load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    assert manifest["name"] == PROVIDER_NAME
    assert manifest["provides_tools"] == [schema["name"] for schema in TOOL_SCHEMAS]
    assert manifest["requires_hermes"] == ">=0.21.6"


def test_nothing_asks_hermes_to_install_dependencies() -> None:
    # Hermes v0.21.x treats any pyproject.toml, and these manifest keys, as a dependency
    # declaration and asks for consent at install time.
    assert not (ROOT / "pyproject.toml").exists()
    assert not (ROOT / "package.json").exists()
    manifest = YAML(typ="safe", pure=True).load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    assert not {"pip_dependencies", "python_dependencies"} & set(manifest)
