from __future__ import annotations

import pytest

from progressive_memory.config import ProviderConfig
from progressive_memory.policy import AgentContextWritePolicy

DEFAULT = ProviderConfig()
CRON_WRITES = ProviderConfig(cron_writes=True)


@pytest.mark.parametrize(
    ("context", "config", "refused"),
    [
        ("primary", DEFAULT, None),
        ("cron", DEFAULT, "read-only in scheduled runs"),
        ("cron", CRON_WRITES, None),
        ("subagent", CRON_WRITES, "read-only in subagent runs"),
        ("flush", DEFAULT, "read-only in flush runs"),
    ],
)
def test_refusal(context: str, config: ProviderConfig, refused: str | None) -> None:
    reason = AgentContextWritePolicy(agent_context=context, config=config).refusal()
    if refused is None:
        assert reason is None
    else:
        assert reason is not None
        assert refused in reason
