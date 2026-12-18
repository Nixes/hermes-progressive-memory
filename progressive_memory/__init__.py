"""progressive-memory: a Hermes MemoryProvider with an always-loaded index and topic files read on
demand. Hermes registers it through ``register(ctx)`` in the repository root's ``__init__.py``."""

from __future__ import annotations

from typing import Protocol

from agent.memory_provider import MemoryProvider

from .provider import PROVIDER_NAME, ProgressiveMemoryProvider

__all__ = ["PROVIDER_NAME", "PluginContext", "ProgressiveMemoryProvider"]


class PluginContext(Protocol):
    def register_memory_provider(self, provider: MemoryProvider) -> None: ...
