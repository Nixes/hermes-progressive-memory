"""Memory tools exposed to the model. Each tool is a class; add one by adding a class."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from datetime import date
from enum import StrEnum
from typing import Any, ClassVar, Protocol, TypeVar

from .index import IndexRenderer
from .models import (
    InvalidMemoryError,
    MemoryHeader,
    MemoryKey,
    MemoryRecord,
    MemoryScope,
    MemoryType,
    validate_description,
    validate_name,
)
from .policy import WritePolicy
from .store import MemoryStore

logger = logging.getLogger(__name__)

JsonObject = dict[str, Any]
_Choice = TypeVar("_Choice", bound=StrEnum)
WriteListener = Callable[[MemoryKey], None]
Clock = Callable[[], date]

_SCOPE_PROPERTY: JsonObject = {
    "type": "string",
    "enum": [scope.value for scope in MemoryScope],
    "description": "'user' for facts about the current person, 'shared' for facts every user benefits from.",
}
_NAME_PROPERTY: JsonObject = {
    "type": "string",
    "description": "Kebab-case slug, unique within the scope, e.g. 'prefers-terse-replies'.",
}


class ToolArgumentError(ValueError):
    pass


class MemoryTool(Protocol):
    SCHEMA: ClassVar[JsonObject]

    def handle(self, args: Mapping[str, Any]) -> JsonObject: ...


def _string(args: Mapping[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolArgumentError(f"'{key}' must be a non-empty string")
    return value.strip()


def _choice(args: Mapping[str, Any], key: str, choices: type[_Choice]) -> _Choice:
    raw = _string(args, key)  # validated outside the try: ToolArgumentError is a ValueError
    try:
        return choices(raw)
    except ValueError:
        raise ToolArgumentError(f"'{key}' must be one of {[choice.value for choice in choices]}") from None


def _key(args: Mapping[str, Any]) -> MemoryKey:
    scope = _choice(args, "scope", MemoryScope)
    return MemoryKey(scope=scope, name=validate_name(_string(args, "name")))


class ReadTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_read",
        "description": "Read one memory file listed in the memory index.",
        "parameters": {
            "type": "object",
            "properties": {"scope": _SCOPE_PROPERTY, "name": _NAME_PROPERTY},
            "required": ["scope", "name"],
        },
    }

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        record = self._store.read(_key(args))
        if record is None:
            return {"found": False}
        header = record.header
        return {
            "found": True,
            "name": header.key.name,
            "scope": header.key.scope.value,
            "type": header.type.value,
            "description": header.description,
            "updated": header.updated.isoformat(),
            "body": record.body,
        }


class WriteTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_write",
        "description": (
            "Create a memory, or replace an existing one in full. Read an existing memory before "
            "replacing it so nothing in it is lost."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "scope": _SCOPE_PROPERTY,
                "name": _NAME_PROPERTY,
                "type": {"type": "string", "enum": [t.value for t in MemoryType]},
                "description": {
                    "type": "string",
                    "description": "One line shown in the index; it decides whether the memory is ever read.",
                },
                "body": {"type": "string", "description": "The fact, in markdown."},
            },
            "required": ["scope", "name", "type", "description", "body"],
        },
    }

    def __init__(
        self, store: MemoryStore, policy: WritePolicy, on_write: WriteListener, clock: Clock
    ) -> None:
        self._store = store
        self._policy = policy
        self._on_write = on_write
        self._clock = clock

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        key = _key(args)
        refusal = self._policy.refusal(key.scope)
        if refusal:
            return {"error": refusal}
        memory_type = _choice(args, "type", MemoryType)
        record = MemoryRecord(
            header=MemoryHeader(
                key=key,
                description=validate_description(_string(args, "description")),
                type=memory_type,
                updated=self._clock(),
            ),
            body=_string(args, "body"),
        )
        outcome = self._store.write(record)
        self._on_write(key)
        return {"result": outcome.value, "name": key.name, "scope": key.scope.value}


class DeleteTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_delete",
        "description": "Delete a memory that is wrong or no longer true.",
        "parameters": {
            "type": "object",
            "properties": {"scope": _SCOPE_PROPERTY, "name": _NAME_PROPERTY},
            "required": ["scope", "name"],
        },
    }

    def __init__(self, store: MemoryStore, policy: WritePolicy, on_write: WriteListener) -> None:
        self._store = store
        self._policy = policy
        self._on_write = on_write

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        key = _key(args)
        refusal = self._policy.refusal(key.scope)
        if refusal:
            return {"error": refusal}
        deleted = self._store.delete(key)
        if deleted:
            self._on_write(key)
        return {"deleted": deleted}


class IndexTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_index",
        "description": (
            "List every memory with its description. Use when the index in the system prompt is "
            "truncated or may be out of date."
        ),
        "parameters": {
            "type": "object",
            "properties": {"scope": {**_SCOPE_PROPERTY, "description": "Optional; omit for both scopes."}},
        },
    }

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        scopes = [_choice(args, "scope", MemoryScope)] if args.get("scope") else list(MemoryScope)
        headers = [header for scope in scopes for header in self._store.list_headers(scope)]
        return {"index": IndexRenderer.render_all(headers)}


TOOL_SCHEMAS: list[JsonObject] = [ReadTool.SCHEMA, WriteTool.SCHEMA, DeleteTool.SCHEMA, IndexTool.SCHEMA]


class ToolDispatcher:
    def __init__(self, tools: list[MemoryTool]) -> None:
        self._tools: dict[str, MemoryTool] = {str(tool.SCHEMA["name"]): tool for tool in tools}

    def dispatch(self, tool_name: str, args: Mapping[str, Any]) -> str:
        tool = self._tools.get(tool_name)
        if tool is None:
            return json.dumps({"error": f"unknown tool {tool_name!r}"})
        try:
            result = tool.handle(args)
        except (ToolArgumentError, InvalidMemoryError) as error:
            result = {"error": str(error)}
        except OSError as error:
            logger.warning("Memory tool %s failed: %s", tool_name, error)
            result = {"error": f"storage error: {error.strerror or error}"}
        return json.dumps(result, ensure_ascii=False)
