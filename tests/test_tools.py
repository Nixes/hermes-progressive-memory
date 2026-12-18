from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

from progressive_memory.config import ProviderConfig
from progressive_memory.models import MemoryHeader, MemoryRecord, MemoryType
from progressive_memory.policy import AgentContextWritePolicy
from progressive_memory.store import FileMemoryStore, MemoryStore, WriteOutcome
from progressive_memory.tools import (
    TOOL_SCHEMAS,
    DeleteTool,
    IndexTool,
    ReadTool,
    ToolDispatcher,
    WriteTool,
)
from tests.support import TODAY, record, write_args


class Recorder:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.headers: list[MemoryHeader | None] = []

    def __call__(self, name: str, header: MemoryHeader | None) -> None:
        self.names.append(name)
        self.headers.append(header)


class FailingStore:
    def list_headers(self) -> list[MemoryHeader]:
        raise OSError(13, "Permission denied")

    def read(self, name: str) -> MemoryRecord | None:
        raise OSError("no errno")

    def write(self, record: MemoryRecord) -> WriteOutcome:
        raise OSError(28, "No space left on device")

    def delete(self, name: str) -> bool:
        raise OSError(13, "Permission denied")


def _dispatcher(store: MemoryStore, recorder: Recorder, context: str = "primary") -> ToolDispatcher:
    policy = AgentContextWritePolicy(agent_context=context, config=ProviderConfig())
    return ToolDispatcher(
        [
            ReadTool(store),
            WriteTool(store, policy, on_write=recorder, clock=lambda: TODAY),
            DeleteTool(store, policy, on_write=recorder),
            IndexTool(store),
        ]
    )


def _run(dispatcher: ToolDispatcher, tool: str, args: dict[str, Any]) -> dict[str, Any]:
    result = json.loads(dispatcher.dispatch(tool, args))
    assert isinstance(result, dict)
    return result


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def dispatcher(store: FileMemoryStore, recorder: Recorder) -> ToolDispatcher:
    return _dispatcher(store, recorder)


def test_schemas_are_well_formed() -> None:
    assert [schema["name"] for schema in TOOL_SCHEMAS] == [
        "pmem_read",
        "pmem_write",
        "pmem_delete",
        "pmem_index",
    ]
    for schema in TOOL_SCHEMAS:
        parameters = schema["parameters"]
        assert parameters["type"] == "object"
        assert set(parameters.get("required", [])) <= set(parameters["properties"])
        assert "scope" not in parameters["properties"]
        assert schema["description"]


def test_unknown_tool(dispatcher: ToolDispatcher) -> None:
    assert _run(dispatcher, "nope", {}) == {"error": "unknown tool 'nope'"}


def test_write_then_read(dispatcher: ToolDispatcher, recorder: Recorder) -> None:
    assert _run(dispatcher, "pmem_write", write_args()) == {"result": "created", "name": "a-memory"}
    assert _run(dispatcher, "pmem_write", write_args(body="New body"))["result"] == "updated"
    assert _run(dispatcher, "pmem_read", {"name": "a-memory"}) == {
        "found": True,
        "name": "a-memory",
        "type": "user",
        "description": "A description",
        "updated": TODAY.isoformat(),
        "body": "New body",
    }
    assert recorder.names == ["a-memory", "a-memory"]


def test_write_uses_the_clock(store: FileMemoryStore, recorder: Recorder) -> None:
    policy = AgentContextWritePolicy("primary", ProviderConfig())
    WriteTool(store, policy, on_write=recorder, clock=lambda: date(2030, 1, 2)).handle(write_args())
    stored = store.read("a-memory")
    assert stored is not None
    assert stored.header.updated == date(2030, 1, 2)


def test_read_missing(dispatcher: ToolDispatcher) -> None:
    assert _run(dispatcher, "pmem_read", {"name": "absent"}) == {"found": False}


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (write_args(name="Bad Name"), "kebab-case"),
        (write_args(type="opinion"), "'type' must be one of"),
        (write_args(description="x" * 201), "exceeds"),
        (write_args(body="   "), "'body' must be a non-empty string"),
        ({"name": "a"}, "'description' must be a non-empty string"),
        ({"name": "a", "description": "d"}, "'type' must be a non-empty string"),
        ({}, "'name' must be a non-empty string"),
        ({**write_args(), "name": 7}, "'name' must be a non-empty string"),
    ],
)
def test_write_rejects_bad_arguments(
    dispatcher: ToolDispatcher, recorder: Recorder, args: dict[str, Any], message: str
) -> None:
    assert message in _run(dispatcher, "pmem_write", args)["error"]
    assert recorder.names == []


def test_writes_refused_by_policy_change_nothing(store: FileMemoryStore, recorder: Recorder) -> None:
    dispatcher = _dispatcher(store, recorder, context="cron")
    assert "read-only" in _run(dispatcher, "pmem_write", write_args())["error"]
    store.write(record())
    assert "read-only" in _run(dispatcher, "pmem_delete", {"name": "a-memory"})["error"]
    assert store.read("a-memory") is not None
    assert recorder.names == []


def test_delete(dispatcher: ToolDispatcher, recorder: Recorder) -> None:
    _run(dispatcher, "pmem_write", write_args())
    written = recorder.headers[-1]
    assert written == MemoryHeader("a-memory", "A description", MemoryType.USER, TODAY)
    recorder.names.clear()
    recorder.headers.clear()
    assert _run(dispatcher, "pmem_delete", {"name": "a-memory"}) == {"deleted": True}
    assert _run(dispatcher, "pmem_delete", {"name": "a-memory"}) == {"deleted": False}
    assert "kebab-case" in _run(dispatcher, "pmem_delete", {"name": "../x"})["error"]
    assert recorder.names == ["a-memory"]
    assert recorder.headers == [None]


def test_index(dispatcher: ToolDispatcher) -> None:
    assert _run(dispatcher, "pmem_index", {}) == {"index": "(no memories)"}
    _run(dispatcher, "pmem_write", write_args("second"))
    _run(dispatcher, "pmem_write", write_args("first"))
    assert _run(dispatcher, "pmem_index", {})["index"].splitlines() == [
        "- first [user] A description",
        "- second [user] A description",
    ]


@pytest.mark.parametrize(
    ("tool", "args", "message"),
    [
        ("pmem_index", {}, "storage error: Permission denied"),
        ("pmem_read", {"name": "a"}, "storage error: no errno"),
        ("pmem_write", write_args(), "storage error: No space left on device"),
        ("pmem_delete", {"name": "a"}, "storage error: Permission denied"),
    ],
)
def test_storage_errors_become_tool_errors(
    recorder: Recorder, tool: str, args: dict[str, Any], message: str
) -> None:
    assert _run(_dispatcher(FailingStore(), recorder), tool, args) == {"error": message}
