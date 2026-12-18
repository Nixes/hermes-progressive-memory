from __future__ import annotations

import json
from pathlib import Path

import pytest

from progressive_memory.config import CONFIG_SCHEMA, ProviderConfig, load_config, save_config
from progressive_memory.prompts import GUIDANCE, OVERFLOW_HINT
from progressive_memory.provider import PROVIDER_NAME, ProgressiveMemoryProvider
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
    assert TOOL_SCHEMAS[0]["name"] == "pmem_read"
    config_schema = provider.get_config_schema()
    assert config_schema == CONFIG_SCHEMA
    config_schema[0]["key"] = "changed"
    assert CONFIG_SCHEMA[0]["key"] == "index_max_chars"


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


def test_system_prompt_block_contains_guidance_and_index(make_provider: ProviderFactory) -> None:
    writer = make_provider()
    call(writer, "pmem_write", **write_args("prefers-terse", description="Wants formal, concise replies"))
    block = make_provider().system_prompt_block()
    assert block.startswith(GUIDANCE)
    assert "### Memory index" in block
    assert "- user/prefers-terse [user] Wants formal, concise replies" in block


def test_empty_index(make_provider: ProviderFactory) -> None:
    assert "(no memories saved yet)" in make_provider().system_prompt_block()


def test_prefetch_ignores_own_writes(make_provider: ProviderFactory) -> None:
    provider = make_provider()
    provider.system_prompt_block()
    call(provider, "pmem_write", **write_args())
    assert provider.prefetch("next turn") == ""


def test_prefetch_reports_other_sessions_changes(make_provider: ProviderFactory) -> None:
    other = make_provider("other")
    call(other, "pmem_write", **write_args("will-change"))
    call(other, "pmem_write", **write_args("will-go"))
    provider = make_provider()
    provider.system_prompt_block()

    call(other, "pmem_write", **write_args("brand-new"))
    call(other, "pmem_write", **write_args("will-change", description="Revised"))
    call(other, "pmem_delete", scope="user", name="will-go")

    lines = provider.prefetch("turn").splitlines()
    assert lines[0] == "Memory index changes since this conversation started:"
    assert sorted(lines[1:]) == [
        "- user/brand-new [user] A description  (new)",
        "- user/will-change [user] Revised  (changed)",
        "- user/will-go  (deleted)",
    ]
    # Cumulative: recall text is per turn, so the same changes are reported again.
    assert provider.prefetch("next turn").splitlines() == lines


def test_new_system_prompt_rebaselines(make_provider: ProviderFactory) -> None:
    provider, other = make_provider(), make_provider("other")
    provider.system_prompt_block()
    call(other, "pmem_write", **write_args())
    assert provider.prefetch("turn")
    provider.system_prompt_block()
    assert provider.prefetch("turn") == ""


def test_users_are_isolated_but_share_the_shared_scope(make_provider: ProviderFactory) -> None:
    alice = make_provider(user_id="alice")
    call(alice, "pmem_write", **write_args("alice-private"))
    call(alice, "pmem_write", **write_args("team-fact", scope="shared"))
    bob_block = make_provider(user_id="bob").system_prompt_block()
    assert "alice-private" not in bob_block
    assert "shared/team-fact" in bob_block


@pytest.mark.parametrize("user_id", [None, "", "   "])
def test_missing_user_id_uses_the_local_scope(make_provider: ProviderFactory, user_id: str | None) -> None:
    call(make_provider(user_id=None), "pmem_write", **write_args("local-fact"))
    assert "user/local-fact" in make_provider(user_id=user_id).system_prompt_block()


def test_numeric_user_ids_are_accepted(make_provider: ProviderFactory) -> None:
    call(make_provider(user_id=1234), "pmem_write", **write_args("numeric"))
    assert "user/numeric" in make_provider(user_id="1234").system_prompt_block()


def test_platform_defaults_to_cli(make_provider: ProviderFactory, hermes_home: Path) -> None:
    provider = ProgressiveMemoryProvider()
    provider.initialize("session", hermes_home=str(hermes_home), user_id="7")
    call(provider, "pmem_write", **write_args())
    assert "user/a-memory" in make_provider(platform="cli", user_id="7").system_prompt_block()


@pytest.mark.parametrize("context", ["cron", "subagent"])
def test_non_primary_runs_are_read_only_by_default(make_provider: ProviderFactory, context: str) -> None:
    result = call(make_provider(agent_context=context), "pmem_write", **write_args())
    assert "read-only" in result["error"]


def test_config_is_read_at_initialize(make_provider: ProviderFactory, hermes_home: Path) -> None:
    save_config(hermes_home, ProviderConfig(index_max_chars=500, shared_writable=False, cron_writes=True))
    cron = make_provider(agent_context="cron")
    assert call(cron, "pmem_write", **write_args())["result"] == "created"
    assert "shared memory is read-only" in call(cron, "pmem_write", **write_args(scope="shared"))["error"]
    for index in range(30):
        call(cron, "pmem_write", **write_args(f"memory-{index}", description="d" * 40))
    assert OVERFLOW_HINT in make_provider().system_prompt_block()


def test_save_config(hermes_home: Path) -> None:
    ProgressiveMemoryProvider().save_config({"index_max_chars": 900, "cron_writes": "true"}, str(hermes_home))
    assert load_config(hermes_home) == ProviderConfig(index_max_chars=900, cron_writes=True)


def test_session_switch_and_shutdown(make_provider: ProviderFactory) -> None:
    provider = make_provider()
    provider.on_session_switch("new", reset=True)
    assert provider.system_prompt_block() != ""
    provider.shutdown()
    assert provider.system_prompt_block() == ""
