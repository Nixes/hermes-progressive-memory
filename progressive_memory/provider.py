"""The Hermes ``MemoryProvider`` adapter. It wires the components together and holds per-session
state; storage, rendering, policy and tools live in their own modules."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from agent.memory_provider import MemoryProvider

from .codec import YamlFrontmatterCodec
from .config import CONFIG_SCHEMA, ProviderConfig, load_config, save_config
from .index import IndexRenderer, snapshot
from .policy import PRIMARY_CONTEXT, AgentContextWritePolicy
from .prompts import OVERFLOW_HINT, changes_block, system_block
from .session_state import (
    FileSessionStateStore,
    InMemorySessionStateStore,
    SessionStateStore,
    SessionTracker,
)
from .store import FileMemoryStore, MemoryStore
from .tools import TOOL_SCHEMAS, DeleteTool, IndexTool, ReadTool, ToolDispatcher, WriteTool

PROVIDER_NAME = "progressive-memory"
DATA_DIR_NAME = "progressive-memory"
SESSION_STATE_DIR_NAME = ".sessions"
# The ``reason`` Hermes passes to on_session_switch for /resume (hermes_cli/cli_session_switch.py).
RESUME_REASON = "resume"


@dataclass(frozen=True, slots=True)
class _Session:
    """Everything bound in ``initialize()``. Never shared between provider instances."""

    store: MemoryStore
    renderer: IndexRenderer
    dispatcher: ToolDispatcher
    tracker: SessionTracker


class ProgressiveMemoryProvider(MemoryProvider):
    def __init__(self) -> None:
        self._session: _Session | None = None

    # -- name and availability -----------------------------------------------------------------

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
        agent_context = str(kwargs.get("agent_context") or PRIMARY_CONTEXT)
        data_dir = hermes_home / DATA_DIR_NAME
        store = FileMemoryStore(data_dir, YamlFrontmatterCodec())
        policy = AgentContextWritePolicy(agent_context=agent_context, config=config)
        # Only primary conversations span provider instances; other runs end with this instance.
        state_store: SessionStateStore = (
            FileSessionStateStore(data_dir / SESSION_STATE_DIR_NAME)
            if agent_context == PRIMARY_CONTEXT
            else InMemorySessionStateStore()
        )
        tracker = SessionTracker.resume(
            state_store,
            session_id,
            current=lambda: snapshot(store.list_headers()),
        )
        self._session = _Session(
            store=store,
            renderer=IndexRenderer(config.index_max_lines, config.index_max_characters, OVERFLOW_HINT),
            dispatcher=ToolDispatcher(
                [
                    ReadTool(store),
                    WriteTool(store, policy, on_write=tracker.record_write, clock=date.today),
                    DeleteTool(store, policy, on_write=tracker.record_write),
                    IndexTool(store),
                ]
            ),
            tracker=tracker,
        )

    def system_prompt_block(self) -> str:
        """Hermes builds the system prompt once per conversation and replays it verbatim, so this
        is the index as of the conversation's start. Later changes reach the model through
        ``prefetch``; the tracker persists what was shown here across provider instances."""
        session = self._session
        if session is None:
            return ""
        headers = session.store.list_headers()
        session.tracker.rebaseline(snapshot(headers))
        return system_block(session.renderer.render(headers))

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Report memories added, changed or deleted outside this conversation that it has not
        been told about yet, within the index budget.

        Hermes keeps the injected text in the conversation and replays it on later turns, so each
        change is reported once. Cheap: one stat per file unless something changed.
        """
        session = self._session
        if session is None:
            return ""
        changes = session.tracker.take_changes(snapshot(session.store.list_headers()))
        return "" if changes.is_empty() else changes_block(session.renderer.render_changes(changes))

    def on_session_switch(
        self,
        new_session_id: str,
        *,
        parent_session_id: str = "",
        reset: bool = False,
        rewound: bool = False,
        **kwargs: Any,
    ) -> None:
        session = self._session
        if session is None:
            return
        store = session.store
        if reset:
            # /new: a new conversation starts from the index as it is now.
            session.tracker.restart(new_session_id, snapshot(store.list_headers()))
            return
        # Compression and /branch continue this conversation under a new id, so its state is
        # carried; /resume returns to another conversation, which keeps its own.
        session.tracker.switch(
            new_session_id,
            carry=kwargs.get("reason") != RESUME_REASON,
            current=lambda: snapshot(store.list_headers()),
        )

    def shutdown(self) -> None:
        self._session = None

    # -- tools ---------------------------------------------------------------------------------

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        return copy.deepcopy(TOOL_SCHEMAS)

    def handle_tool_call(self, tool_name: str, args: dict[str, Any], **kwargs: Any) -> str:
        session = self._session
        if session is None:
            return '{"error": "memory provider is not initialized"}'
        return session.dispatcher.dispatch(tool_name, args)

    # -- configuration -------------------------------------------------------------------------

    def get_config_schema(self) -> list[dict[str, Any]]:
        return copy.deepcopy(CONFIG_SCHEMA)

    def save_config(self, values: dict[str, Any], hermes_home: str) -> None:
        save_config(Path(hermes_home), ProviderConfig.from_mapping(values))
