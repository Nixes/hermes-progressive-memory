"""When memory may be written."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .config import ProviderConfig

PRIMARY_CONTEXT = "primary"
CRON_CONTEXT = "cron"


class WritePolicy(Protocol):
    def refusal(self) -> str | None:
        """Return a reason when writes are not allowed, otherwise None."""
        ...


@dataclass(frozen=True, slots=True)
class AgentContextWritePolicy:
    agent_context: str
    config: ProviderConfig

    def refusal(self) -> str | None:
        if self.agent_context == PRIMARY_CONTEXT:
            return None
        if self.agent_context == CRON_CONTEXT:
            return None if self.config.cron_writes else "memory is read-only in scheduled runs"
        return f"memory is read-only in {self.agent_context} runs"
