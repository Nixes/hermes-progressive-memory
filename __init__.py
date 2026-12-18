"""Hermes entry point for the progressive-memory MemoryProvider plugin.

Hermes imports this directory as a package and calls ``register(ctx)``, which calls
``ctx.register_memory_provider(...)``. The implementation lives in the ``progressive_memory``
package beside this file.
"""

if __package__:  # loaded by Hermes as a package
    from .progressive_memory import register
else:  # loaded as a top-level module, as pytest does when it collects the repository root
    from progressive_memory import register

__all__ = ["register"]
