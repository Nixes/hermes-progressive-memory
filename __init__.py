"""Hermes entry point for the progressive-memory MemoryProvider plugin.

Hermes imports this directory as a package and calls ``register(ctx)``. Its provider discovery
looks for a ``register_memory_provider(...)`` call in this file, so the call stays here rather than
in the ``progressive_memory`` package beside it, which holds the implementation.
"""

if __package__:  # loaded by Hermes as a package
    from .progressive_memory import PluginContext, ProgressiveMemoryProvider
else:  # loaded as a top-level module, as pytest does when it collects the repository root
    from progressive_memory import PluginContext, ProgressiveMemoryProvider

__all__ = ["register"]


def register(ctx: PluginContext) -> None:
    # A new instance per load: Hermes refuses an instance another agent has already bound.
    ctx.register_memory_provider(ProgressiveMemoryProvider())
