"""The Hermes ``MemoryProvider`` adapter. It wires the components together and holds per-session
state; storage, rendering, policy and tools live in their own modules."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from agent.memory_provider import MemoryProvider

from .codec import YamlFrontmatterCodec
from .config import CONFIG_SCHEMA, ProviderConfig, load_config, save_config
from .index import IndexChanges, IndexRenderer, diff, snapshot
from .models import MemoryHeader, MemoryKey, MemoryScope
from .policy import PRIMARY_CONTEXT, AgentContextWritePolicy
from .prompts import OVERFLOW_HINT, changes_block, system_block
from .scope import SessionIdentity, scope_roots
from .store import FileMemoryStore, MemoryStore
from .tools import TOOL_SCHEMAS, DeleteTool, IndexTool, ReadTool, ToolDispatcher, WriteTool

PROVIDER_NAME = "progressive-memory"


class _SessionState:
    """The index baseline and this session's own writes, shared by tool calls and prefetch."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._baseline: dict[MemoryKey, MemoryHeader] = {}
        self._own_writes: set[MemoryKey] = set()

    def record_write(self, key: MemoryKey) -> None:
        with self._lock:
            self._own_writes.add(key)

    def reset(self, baseline: dict[MemoryKey, MemoryHeader]) -> None:
        with self._lock:
            self._baseline = baseline
            self._own_writes.clear()

    def changes(self, current: dict[MemoryKey, MemoryHeader]) -> IndexChanges:
        with self._lock:
            return diff(self._baseline, current, ignore=frozenset(self._own_writes))


@dataclass(frozen=True, slots=True)
class _Session:
    """Everything bound in ``initialize()``. Never shared between provider instances."""

    store: MemoryStore
    renderer: IndexRenderer
    dispatcher: ToolDispatcher
    state: _SessionState


class ProgressiveMemoryProvider(MemoryProvider):
    def __init__(self) -> None:
        self._session: _Session | None = None

    # -- identity and availability -------------------------------------------------------------

    @property
    def name(self) -> str:
        return PROVIDER_NAME

    def is_available(self) -> bool:
        # Local files only: no credentials or services. The one third-party import, ruamel.yaml,
        # is a Hermes core dependency; if it were missing the plugin would fail at import instead.
        return True

    # -- lifecycle -----------------------------------------------------------------------------

    def initialize(self, session_id: str, **kwargs: Any) -> None:
        hermes_home = Path(kwargs["hermes_home"])
        config = load_config(hermes_home)
        identity = SessionIdentity(
            platform=str(kwargs.get("platform") or "cli"),
            user_id=_optional_str(kwargs.get("user_id")),
        )
        agent_context = str(kwargs.get("agent_context") or PRIMARY_CONTEXT)
        store = FileMemoryStore(scope_roots(hermes_home, identity), YamlFrontmatterCodec())
        policy = AgentContextWritePolicy(agent_context=agent_context, config=config)
        state = _SessionState()
        self._session = _Session(
            store=store,
            renderer=IndexRenderer(config.index_max_chars, OVERFLOW_HINT),
            dispatcher=ToolDispatcher(
                [
                    ReadTool(store),
                    WriteTool(store, policy, on_write=state.record_write, clock=date.today),
                    DeleteTool(store, policy, on_write=state.record_write),
                    IndexTool(store),
                ]
            ),
            state=state,
        )

    def system_prompt_block(self) -> str:
        """Hermes builds the system prompt once per session and replays it verbatim, so this is
        the index as of session start. Later changes reach the model through ``prefetch``."""
        session = self._session
        if session is None:
            return ""
        headers_by_scope = self._headers_by_scope(session.store)
        session.state.reset(snapshot(h for headers in headers_by_scope.values() for h in headers))
        return system_block(session.renderer.render(headers_by_scope))

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Report memories that other sessions added, changed or deleted since session start.

        Recall text is injected per turn rather than stored in the transcript, so the cumulative
        set of changes is returned on every turn. Cheap: one stat per file unless something changed.
        """
        session = self._session
        if session is None:
            return ""
        current = snapshot(h for headers in self._headers_by_scope(session.store).values() for h in headers)
        changes = session.state.changes(current)
        return "" if changes.is_empty() else changes_block(changes.render())

    def on_session_switch(
        self,
        new_session_id: str,
        *,
        parent_session_id: str = "",
        reset: bool = False,
        rewound: bool = False,
        **kwargs: Any,
    ) -> None:
        # A reset starts a new conversation whose system prompt is rebuilt, which re-baselines
        # through system_prompt_block(); nothing else to do here.
        return None

    def shutdown(self) -> None:
        self._session = None

    # -- tools ---------------------------------------------------------------------------------

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        return [dict(schema) for schema in TOOL_SCHEMAS]

    def handle_tool_call(self, tool_name: str, args: dict[str, Any], **kwargs: Any) -> str:
        session = self._session
        if session is None:
            return '{"error": "memory provider is not initialized"}'
        return session.dispatcher.dispatch(tool_name, args)

    # -- configuration -------------------------------------------------------------------------

    def get_config_schema(self) -> list[dict[str, Any]]:
        return [dict(field_spec) for field_spec in CONFIG_SCHEMA]

    def save_config(self, values: dict[str, Any], hermes_home: str) -> None:
        save_config(Path(hermes_home), ProviderConfig.from_mapping(values))

    # -- helpers -------------------------------------------------------------------------------

    @staticmethod
    def _headers_by_scope(store: MemoryStore) -> dict[MemoryScope, list[MemoryHeader]]:
        return {scope: store.list_headers(scope) for scope in MemoryScope}


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
