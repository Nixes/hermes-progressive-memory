from __future__ import annotations

import pytest

from progressive_memory.config import ProviderConfig
from progressive_memory.models import MemoryScope
from progressive_memory.policy import AgentContextWritePolicy

DEFAULT = ProviderConfig()


@pytest.mark.parametrize(
    ("context", "config", "scope", "refused"),
    [
        ("primary", DEFAULT, MemoryScope.USER, None),
        ("primary", DEFAULT, MemoryScope.SHARED, None),
        ("primary", ProviderConfig(shared_writable=False), MemoryScope.USER, None),
        ("primary", ProviderConfig(shared_writable=False), MemoryScope.SHARED, "shared memory is read-only"),
        ("cron", DEFAULT, MemoryScope.USER, "read-only in scheduled runs"),
        ("cron", ProviderConfig(cron_writes=True), MemoryScope.USER, None),
        ("cron", ProviderConfig(cron_writes=True, shared_writable=False), MemoryScope.SHARED, "shared"),
        ("subagent", ProviderConfig(cron_writes=True), MemoryScope.USER, "read-only in subagent runs"),
        ("flush", DEFAULT, MemoryScope.USER, "read-only in flush runs"),
    ],
)
def test_refusal(context: str, config: ProviderConfig, scope: MemoryScope, refused: str | None) -> None:
    reason = AgentContextWritePolicy(agent_context=context, config=config).refusal(scope)
    if refused is None:
        assert reason is None
    else:
        assert reason is not None
        assert refused in reason
