"""progressive-memory: a Hermes MemoryProvider with an always-loaded index and topic files read on
demand."""

from __future__ import annotations

from typing import Protocol

from agent.memory_provider import MemoryProvider

from .provider import PROVIDER_NAME, ProgressiveMemoryProvider

__all__ = ["PROVIDER_NAME", "PluginContext", "ProgressiveMemoryProvider", "register"]


class PluginContext(Protocol):
    def register_memory_provider(self, provider: MemoryProvider) -> None: ...


def register(ctx: PluginContext) -> None:
    # A new instance per load: Hermes refuses an instance another agent has already bound.
    ctx.register_memory_provider(ProgressiveMemoryProvider())
