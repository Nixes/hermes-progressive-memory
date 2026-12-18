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
    MemoryRecord,
    MemoryType,
    validate_description,
    validate_name,
)
from .policy import WritePolicy
from .store import MemoryStore

logger = logging.getLogger(__name__)

JsonObject = dict[str, Any]
_Choice = TypeVar("_Choice", bound=StrEnum)
WriteListener = Callable[[str, MemoryHeader | None], None]
"""Told of each write (the new header) and delete (None) made through the tools."""
Clock = Callable[[], date]

_NAME_PROPERTY: JsonObject = {
    "type": "string",
    "description": "Kebab-case slug, unique across all memories, e.g. 'prefers-terse-replies'.",
}
_NAME_ONLY: JsonObject = {
    "type": "object",
    "properties": {"name": _NAME_PROPERTY},
    "required": ["name"],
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
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # lone surrogates: the file could not be written
        raise ToolArgumentError(f"'{key}' is not valid Unicode text") from None
    return value.strip()


def _choice(args: Mapping[str, Any], key: str, choices: type[_Choice]) -> _Choice:
    raw = _string(args, key)  # validated outside the try: ToolArgumentError is a ValueError
    try:
        return choices(raw)
    except ValueError:
        raise ToolArgumentError(f"'{key}' must be one of {[choice.value for choice in choices]}") from None


def _name(args: Mapping[str, Any]) -> str:
    return validate_name(_string(args, "name"))


class ReadTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_read",
        "description": "Read one memory file listed in the memory index.",
        "parameters": _NAME_ONLY,
    }

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        record = self._store.read(_name(args))
        if record is None:
            return {"found": False}
        header = record.header
        return {
            "found": True,
            "name": header.name,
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
                "name": _NAME_PROPERTY,
                "type": {"type": "string", "enum": [t.value for t in MemoryType]},
                "description": {
                    "type": "string",
                    "description": "One line shown in the index; it decides whether the memory is ever read.",
                },
                "body": {"type": "string", "description": "The fact, in markdown."},
            },
            "required": ["name", "type", "description", "body"],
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
        refusal = self._policy.refusal()
        if refusal:
            return {"error": refusal}
        name = _name(args)
        record = MemoryRecord(
            header=MemoryHeader(
                name=name,
                description=validate_description(_string(args, "description")),
                type=_choice(args, "type", MemoryType),
                updated=self._clock(),
            ),
            body=_string(args, "body"),
        )
        outcome = self._store.write(record)
        self._on_write(name, record.header)
        return {"result": outcome.value, "name": name}


class DeleteTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_delete",
        "description": "Delete a memory that is wrong or no longer true.",
        "parameters": _NAME_ONLY,
    }

    def __init__(self, store: MemoryStore, policy: WritePolicy, on_write: WriteListener) -> None:
        self._store = store
        self._policy = policy
        self._on_write = on_write

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        refusal = self._policy.refusal()
        if refusal:
            return {"error": refusal}
        name = _name(args)
        deleted = self._store.delete(name)
        if deleted:
            self._on_write(name, None)
        return {"deleted": deleted}


class IndexTool:
    SCHEMA: ClassVar[JsonObject] = {
        "name": "pmem_index",
        "description": (
            "List every memory with its description. Use when the index in the system prompt is "
            "truncated or may be out of date."
        ),
        "parameters": {"type": "object", "properties": {}},
    }

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def handle(self, args: Mapping[str, Any]) -> JsonObject:
        return {"index": IndexRenderer.render_all(self._store.list_headers())}


TOOL_SCHEMAS: list[JsonObject] = [ReadTool.SCHEMA, WriteTool.SCHEMA, DeleteTool.SCHEMA, IndexTool.SCHEMA]


class ToolDispatcher:
    def __init__(self, tools: list[MemoryTool]) -> None:
        self._tools: dict[str, MemoryTool] = {str(tool.SCHEMA["name"]): tool for tool in tools}

    def dispatch(self, tool_name: str, args: object) -> str:
        """Run a tool and return its JSON result. Never raises for bad input or storage errors."""
        tool = self._tools.get(tool_name)
        if tool is None:
            return json.dumps({"error": f"unknown tool {tool_name!r}"})
        if not isinstance(args, Mapping):
            return json.dumps({"error": "tool arguments must be a JSON object"})
        try:
            result = tool.handle(args)
        except (ToolArgumentError, InvalidMemoryError, UnicodeError) as error:
            result = {"error": str(error)}
        except OSError as error:
            logger.warning("Memory tool %s failed: %s", tool_name, error)
            result = {"error": f"storage error: {error.strerror or error}"}
        return json.dumps(result, ensure_ascii=False)
