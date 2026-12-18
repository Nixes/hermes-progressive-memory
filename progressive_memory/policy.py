"""Who may write which memories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .config import ProviderConfig
from .models import MemoryScope

PRIMARY_CONTEXT = "primary"
CRON_CONTEXT = "cron"


class WritePolicy(Protocol):
    def refusal(self, scope: MemoryScope) -> str | None:
        """Return a reason when a write to ``scope`` is not allowed, otherwise None."""
        ...


@dataclass(frozen=True, slots=True)
class AgentContextWritePolicy:
    agent_context: str
    config: ProviderConfig

    def refusal(self, scope: MemoryScope) -> str | None:
        if self.agent_context == CRON_CONTEXT and not self.config.cron_writes:
            return "memory is read-only in scheduled runs"
        if self.agent_context not in (PRIMARY_CONTEXT, CRON_CONTEXT):
            return f"memory is read-only in {self.agent_context} runs"
        if scope is MemoryScope.SHARED and not self.config.shared_writable:
            return "shared memory is read-only for this agent"
        return None
