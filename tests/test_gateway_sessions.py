"""Regression tests for conversations that span several provider instances.

The Hermes gateway builds a fresh agent, and so a fresh provider, for each turn, and replays the
stored system prompt without calling ``system_prompt_block()`` again. Restarts and resumed sessions
behave the same way.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from progressive_memory.config import ProviderConfig, save_config
from progressive_memory.index import text_size
from progressive_memory.prompts import OVERFLOW_HINT
from progressive_memory.provider import DATA_DIR_NAME, SESSION_STATE_DIR_NAME
from tests.support import ProviderFactory, call, write_args


def _seed(make_provider: ProviderFactory, *names: str) -> None:
    writer = make_provider("seed")
    for name in names:
        call(writer, "pmem_write", **write_args(name))


def test_later_turns_do_not_report_existing_memories_as_new(make_provider: ProviderFactory) -> None:
    _seed(make_provider, "existing-one", "existing-two")
    first_turn = make_provider("chat")
    first_turn.system_prompt_block()
    second_turn = make_provider("chat", resumed=True)
    assert second_turn.prefetch("turn 2") == ""


def test_later_turns_do_not_report_the_conversations_own_writes(make_provider: ProviderFactory) -> None:
    first_turn = make_provider("chat")
    first_turn.system_prompt_block()
    call(first_turn, "pmem_write", **write_args("written-in-turn-one"))
    assert make_provider("chat", resumed=True).prefetch("turn 2") == ""


def test_later_turns_report_changes_from_other_conversations(make_provider: ProviderFactory) -> None:
    make_provider("chat").system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("from-elsewhere"))
    report = make_provider("chat", resumed=True).prefetch("turn 2")
    assert "- from-elsewhere [user] A description  (new)" in report


def test_each_change_is_reported_on_one_turn_only(make_provider: ProviderFactory) -> None:
    # Hermes stores each turn's injected text and replays it, so a repeat would pile up copies.
    make_provider("chat").system_prompt_block()
    other = make_provider("other-chat")
    call(other, "pmem_write", **write_args("from-elsewhere"))
    assert "from-elsewhere" in make_provider("chat", resumed=True).prefetch("turn 2")
    assert make_provider("chat", resumed=True).prefetch("turn 3") == ""
    call(other, "pmem_delete", name="from-elsewhere")
    report = make_provider("chat", resumed=True).prefetch("turn 4").splitlines()
    assert report[1:] == ["- from-elsewhere  (deleted)"]
    assert make_provider("chat", resumed=True).prefetch("turn 5") == ""


def test_resumed_session_without_saved_state_reports_nothing_old(make_provider: ProviderFactory) -> None:
    _seed(make_provider, "existing-one")
    resumed = make_provider("from-before-the-plugin", resumed=True)
    assert resumed.prefetch("turn") == ""
    call(make_provider("other-chat"), "pmem_write", **write_args("later"))
    assert "later" in make_provider("from-before-the-plugin", resumed=True).prefetch("turn")


def test_compression_carries_state_to_the_new_session_id(make_provider: ProviderFactory) -> None:
    _seed(make_provider, "existing")
    provider = make_provider("parent")
    provider.system_prompt_block()
    call(provider, "pmem_write", **write_args("own-write"))
    provider.on_session_switch("child", parent_session_id="parent", reset=False)
    call(make_provider("other-chat"), "pmem_write", **write_args("from-elsewhere"))
    report = make_provider("child", resumed=True).prefetch("turn").splitlines()
    assert report[1:] == ["- from-elsewhere [user] A description  (new)"]


def test_reset_starts_from_the_current_index(make_provider: ProviderFactory) -> None:
    provider = make_provider("old")
    provider.system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("before-reset"))
    provider.on_session_switch("new", reset=True)
    assert provider.prefetch("turn") == ""
    assert make_provider("new", resumed=True).prefetch("turn") == ""


def test_resume_keeps_the_resumed_conversations_state(make_provider: ProviderFactory) -> None:
    make_provider("old").system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("added-while-away"))
    provider = make_provider("current")
    provider.system_prompt_block()  # the current conversation already lists the new memory
    provider.on_session_switch("old", parent_session_id="current", reset=False, reason="resume")
    assert "added-while-away" in provider.prefetch("turn")
    assert make_provider("old", resumed=True).prefetch("turn") == ""  # reported once
    assert make_provider("current", resumed=True).prefetch("turn") == ""


def test_resume_of_a_session_without_state_takes_the_current_index(make_provider: ProviderFactory) -> None:
    provider = make_provider("current")
    provider.system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("existing"))
    provider.on_session_switch("from-before-the-plugin", parent_session_id="current", reason="resume")
    assert provider.prefetch("turn") == ""
    assert make_provider("from-before-the-plugin", resumed=True).prefetch("turn") == ""


def test_branch_carries_state_to_the_new_session_id(make_provider: ProviderFactory) -> None:
    provider = make_provider("parent")
    provider.system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("from-elsewhere"))
    provider.on_session_switch("branch", parent_session_id="parent", reset=False, reason="branch")
    assert "from-elsewhere" in make_provider("branch", resumed=True).prefetch("turn")


def test_undo_keeps_the_conversations_state(make_provider: ProviderFactory) -> None:
    provider = make_provider("chat")
    provider.system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("from-elsewhere"))
    provider.on_session_switch("chat", parent_session_id="", reset=False, rewound=True)
    assert "from-elsewhere" in provider.prefetch("turn")


@pytest.mark.parametrize("context", ["cron", "subagent", "flush"])
def test_non_primary_runs_leave_no_session_files(
    make_provider: ProviderFactory, hermes_home: Path, context: str
) -> None:
    provider = make_provider("run", agent_context=context)
    provider.system_prompt_block()
    call(make_provider("other-chat"), "pmem_write", **write_args("from-elsewhere"))
    assert "from-elsewhere" in provider.prefetch("turn")
    state_dir = hermes_home / DATA_DIR_NAME / SESSION_STATE_DIR_NAME
    assert len(list(state_dir.glob("*.json"))) == 1  # only other-chat's


def test_session_switch_before_initialize_is_ignored(make_provider: ProviderFactory) -> None:
    from progressive_memory.provider import ProgressiveMemoryProvider

    ProgressiveMemoryProvider().on_session_switch("anything", reset=True)


def test_change_reports_respect_the_budget(make_provider: ProviderFactory, hermes_home: Path) -> None:
    save_config(hermes_home, ProviderConfig(index_max_characters=500))
    make_provider("chat").system_prompt_block()
    other = make_provider("other-chat")
    for index in range(40):
        call(other, "pmem_write", **write_args(f"memory-{index}", description="d" * 40))
    report = make_provider("chat", resumed=True).prefetch("turn")
    listed = report.split("\n", 1)[1]  # after the heading
    assert listed.endswith(OVERFLOW_HINT)
    assert text_size(listed) <= 500


def test_session_state_lives_beside_the_memories(make_provider: ProviderFactory, hermes_home: Path) -> None:
    make_provider("chat").system_prompt_block()
    state_dir = hermes_home / DATA_DIR_NAME / SESSION_STATE_DIR_NAME
    assert len(list(state_dir.glob("*.json"))) == 1
    assert "(no memories saved yet)" in make_provider("chat").system_prompt_block()
