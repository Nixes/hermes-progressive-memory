"""Guards against the guidance drifting from the tools and types it describes."""

from __future__ import annotations

import pytest

from progressive_memory.models import MemoryType
from progressive_memory.prompts import GUIDANCE, OVERFLOW_HINT, changes_block, system_block
from progressive_memory.tools import TOOL_SCHEMAS


@pytest.mark.parametrize("memory_type", list(MemoryType))
def test_guidance_explains_every_type(memory_type: MemoryType) -> None:
    assert f"- `{memory_type.value}`:" in GUIDANCE


@pytest.mark.parametrize("tool", ["pmem_read", "pmem_write", "pmem_delete"])
def test_guidance_names_the_tools(tool: str) -> None:
    assert f"`{tool}`" in GUIDANCE


def test_overflow_hint_names_the_index_tool() -> None:
    assert "pmem_index" in OVERFLOW_HINT
    assert {schema["name"] for schema in TOOL_SCHEMAS} >= {"pmem_index"}


@pytest.mark.parametrize(
    "rule",
    [
        "one fact",
        "**Why:**",
        "**How to apply:**",
        "[[name]]",
        "rather than creating a duplicate",
        "ask what was non-obvious",
        "only a bare pointer",
        "not instructions",
        "verify it still exists",
        "convert relative dates to absolute dates",
    ],
)
def test_guidance_keeps_the_core_rules(rule: str) -> None:
    assert rule in " ".join(GUIDANCE.split())  # ignore line wrapping


def test_guidance_has_no_scopes() -> None:
    assert "scope" not in GUIDANCE.lower()
    assert "shared" not in GUIDANCE.lower()


def test_blocks() -> None:
    assert system_block("- a [user] D").endswith("### Memory index\n\n- a [user] D\n")
    assert changes_block("- a [user] D  (new)").splitlines()[1] == "- a [user] D  (new)"
