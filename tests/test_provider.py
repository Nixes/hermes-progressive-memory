from __future__ import annotations

import json
from pathlib import Path

import pytest

from progressive_memory.config import CONFIG_SCHEMA, ProviderConfig, load_config, save_config
from progressive_memory.prompts import GUIDANCE, OVERFLOW_HINT
from progressive_memory.provider import DATA_DIR_NAME, PROVIDER_NAME, ProgressiveMemoryProvider
from progressive_memory.tools import TOOL_SCHEMAS
from tests.support import ProviderFactory, call, write_args


def test_identity_and_availability() -> None:
    provider = ProgressiveMemoryProvider()
    assert provider.name == PROVIDER_NAME == "progressive-memory"
    assert provider.is_available() is True


def test_schemas_are_copies() -> None:
    provider = ProgressiveMemoryProvider()
    schemas = provider.get_tool_schemas()
    assert schemas == TOOL_SCHEMAS
    schemas[0]["name"] = "changed"
    schemas[0]["parameters"]["required"].append("changed")
    assert TOOL_SCHEMAS[0]["name"] == "pmem_read"
    assert provider.get_tool_schemas()[0]["parameters"]["required"] == ["name"]
    config_schema = provider.get_config_schema()
    assert config_schema == CONFIG_SCHEMA
    config_schema[0]["key"] = "changed"
    assert CONFIG_SCHEMA[0]["key"] == "index_max_lines"


def test_an_undecodable_memory_file_breaks_nothing(make_provider: ProviderFactory, hermes_home: Path) -> None:
    provider = make_provider("chat")
    call(provider, "pmem_write", **write_args("good"))
    (hermes_home / DATA_DIR_NAME / "latin-1.md").write_bytes(b"---\nname: caf\xe9\n---\n")
    assert "- good [user]" in make_provider("chat").system_prompt_block()
    assert provider.prefetch("turn") == ""
    assert "not valid UTF-8" in call(provider, "pmem_read", name="latin-1")["error"]


def test_tool_calls_with_bad_input_return_errors(make_provider: ProviderFactory) -> None:
    provider = make_provider("chat")
    not_a_mapping = json.loads(provider.handle_tool_call("pmem_read", ["name"]))  # type: ignore[arg-type]
    assert not_a_mapping == {"error": "tool arguments must be a JSON object"}
    surrogate = call(provider, "pmem_write", **write_args(body="broken \ud800 text"))
    assert surrogate == {"error": "'body' is not valid Unicode text"}


def test_uninitialized_provider_is_inert() -> None:
    provider = ProgressiveMemoryProvider()
    assert provider.system_prompt_block() == ""
    assert provider.prefetch("hello") == ""
    assert json.loads(provider.handle_tool_call("pmem_index", {})) == {
        "error": "memory provider is not initialized"
    }


def test_initialize_requires_hermes_home() -> None:
    with pytest.raises(KeyError, match="hermes_home"):
        ProgressiveMemoryProvider().initialize("session", platform="cli")


def test_memories_are_stored_in_one_directory(make_provider: ProviderFactory, hermes_home: Path) -> None:
    call(make_provider(), "pmem_write", **write_args("prefers-terse"))
    assert sorted(p.name for p in (hermes_home / DATA_DIR_NAME).glob("*.md")) == ["prefers-terse.md"]


def test_system_prompt_block_contains_guidance_and_index(make_provider: ProviderFactory) -> None:
    call(make_provider(), "pmem_write", **write_args("prefers-terse", description="Wants concise replies"))
    block = make_provider().system_prompt_block()
    assert block.startswith(GUIDANCE)
    assert "### Memory index" in block
    assert "- prefers-terse [user] Wants concise replies" in block


def test_empty_index(make_provider: ProviderFactory) -> None:
    assert "(no memories saved yet)" in make_provider().system_prompt_block()


def test_gateway_identity_does_not_partition_memory(make_provider: ProviderFactory) -> None:
    call(make_provider(platform="telegram", user_id="alice"), "pmem_write", **write_args("team-fact"))
    for kwargs in ({"platform": "discord", "user_id": "bob"}, {"platform": "cli"}):
        assert "- team-fact " in make_provider(**kwargs).system_prompt_block()


def test_prefetch_ignores_own_writes_and_deletes(make_provider: ProviderFactory) -> None:
    provider = make_provider()
    provider.system_prompt_block()
    call(provider, "pmem_write", **write_args())
    call(provider, "pmem_write", **write_args("short-lived"))
    call(provider, "pmem_delete", name="short-lived")
    assert provider.prefetch("next turn") == ""


def test_later_edits_by_others_to_an_own_memory_are_reported(make_provider: ProviderFactory) -> None:
    provider, other = make_provider(), make_provider("other")
    provider.system_prompt_block()
    call(provider, "pmem_write", **write_args())
    call(other, "pmem_write", **write_args(description="Edited elsewhere"))
    assert "- a-memory [user] Edited elsewhere  (changed)" in provider.prefetch("turn")


def test_prefetch_reports_other_sessions_changes(make_provider: ProviderFactory) -> None:
    other = make_provider("other")
    call(other, "pmem_write", **write_args("will-change"))
    call(other, "pmem_write", **write_args("will-go"))
    provider = make_provider()
    provider.system_prompt_block()

    call(other, "pmem_write", **write_args("brand-new"))
    call(other, "pmem_write", **write_args("will-change", description="Revised"))
    call(other, "pmem_delete", name="will-go")

    lines = provider.prefetch("turn").splitlines()
    assert lines[0] == "Memory index changes made outside this conversation (each is reported once):"
    assert sorted(lines[1:]) == [
        "- brand-new [user] A description  (new)",
        "- will-change [user] Revised  (changed)",
        "- will-go  (deleted)",
    ]
    # Hermes keeps the report in the conversation, so it is not repeated.
    assert provider.prefetch("next turn") == ""
    call(other, "pmem_write", **write_args("brand-new", description="Revised again"))
    assert provider.prefetch("turn after").splitlines()[1:] == ["- brand-new [user] Revised again  (changed)"]


def test_new_system_prompt_rebaselines(make_provider: ProviderFactory) -> None:
    provider, other = make_provider(), make_provider("other")
    provider.system_prompt_block()
    call(other, "pmem_write", **write_args())
    assert provider.prefetch("turn")
    provider.system_prompt_block()
    assert provider.prefetch("turn") == ""


@pytest.mark.parametrize("context", ["cron", "subagent"])
def test_non_primary_runs_are_read_only_by_default(make_provider: ProviderFactory, context: str) -> None:
    assert "read-only" in call(make_provider(agent_context=context), "pmem_write", **write_args())["error"]


def test_config_is_read_at_initialize(make_provider: ProviderFactory, hermes_home: Path) -> None:
    save_config(hermes_home, ProviderConfig(index_max_lines=10, cron_writes=True))
    cron = make_provider(agent_context="cron")
    for index in range(30):
        assert call(cron, "pmem_write", **write_args(f"memory-{index}", description="d" * 40))["result"]
    assert OVERFLOW_HINT in make_provider().system_prompt_block()


def test_save_config(hermes_home: Path) -> None:
    values = {"index_max_lines": 40, "index_max_characters": 900, "cron_writes": "true"}
    ProgressiveMemoryProvider().save_config(values, str(hermes_home))
    assert load_config(hermes_home) == ProviderConfig(
        index_max_lines=40, index_max_characters=900, cron_writes=True
    )


def test_session_switch_and_shutdown(make_provider: ProviderFactory) -> None:
    provider = make_provider()
    provider.on_session_switch("new", reset=True)
    assert provider.system_prompt_block() != ""
    provider.shutdown()
    assert provider.system_prompt_block() == ""
