"""Shared test builders."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Any

from progressive_memory.models import MemoryHeader, MemoryKey, MemoryRecord, MemoryScope, MemoryType
from progressive_memory.provider import ProgressiveMemoryProvider

TODAY = date(2026, 12, 18)

ProviderFactory = Callable[..., ProgressiveMemoryProvider]


def record(
    name: str = "a-memory",
    *,
    scope: MemoryScope = MemoryScope.USER,
    description: str = "A description",
    memory_type: MemoryType = MemoryType.USER,
    updated: date = TODAY,
    body: str = "Body text",
) -> MemoryRecord:
    return MemoryRecord(
        header=MemoryHeader(
            key=MemoryKey(scope=scope, name=name),
            description=description,
            type=memory_type,
            updated=updated,
        ),
        body=body,
    )


def call(provider: ProgressiveMemoryProvider, tool: str, **args: Any) -> dict[str, Any]:
    result = json.loads(provider.handle_tool_call(tool, args))
    assert isinstance(result, dict)
    return result


def write_args(name: str = "a-memory", *, scope: str = "user", **overrides: str) -> dict[str, str]:
    return {
        "scope": scope,
        "name": name,
        "type": "user",
        "description": "A description",
        "body": "Body text",
        **overrides,
    }
