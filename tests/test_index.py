from __future__ import annotations

from datetime import date

from progressive_memory.index import IndexChanges, IndexRenderer, diff, snapshot
from progressive_memory.models import MemoryHeader, MemoryKey, MemoryScope, MemoryType
from tests.support import record

HINT = "Call pmem_index."


def _header(
    name: str, *, day: int = 1, scope: MemoryScope = MemoryScope.USER, description: str = "D"
) -> MemoryHeader:
    return record(name, scope=scope, updated=date(2026, 12, day), description=description).header


def test_snapshot_keys_headers_by_key() -> None:
    header = _header("a")
    assert snapshot([header]) == {header.key: header}


def test_render_reports_an_empty_index() -> None:
    assert IndexRenderer(1000, HINT).render({MemoryScope.USER: [], MemoryScope.SHARED: []}) == (
        "(no memories saved yet)"
    )


def test_render_lists_most_recent_first_across_scopes() -> None:
    rendered = IndexRenderer(1000, HINT).render(
        {
            MemoryScope.USER: [_header("old", day=1), _header("new", day=3)],
            MemoryScope.SHARED: [_header("middle", day=2, scope=MemoryScope.SHARED)],
        }
    )
    assert rendered.splitlines() == [
        "- user/new [user] D",
        "- shared/middle [user] D",
        "- user/old [user] D",
    ]


def test_render_includes_type_and_description() -> None:
    header = record("tone", memory_type=MemoryType.FEEDBACK, description="Keep it formal").header
    assert IndexRenderer(1000, HINT).render({MemoryScope.USER: [header]}) == (
        "- user/tone [feedback] Keep it formal"
    )


def test_render_truncates_to_budget_with_a_hint() -> None:
    headers = [_header(f"memory-{day}", day=day) for day in range(1, 11)]
    line_length = len("- user/memory-10 [user] D") + 1
    rendered = IndexRenderer(line_length * 3, HINT).render({MemoryScope.USER: headers})
    lines = rendered.splitlines()
    assert lines[:3] == ["- user/memory-10 [user] D", "- user/memory-9 [user] D", "- user/memory-8 [user] D"]
    assert lines[3] == f"... 7 older entries not shown. {HINT}"


def test_render_all_is_sorted_by_name_without_budget() -> None:
    headers = [_header("b"), _header("a", scope=MemoryScope.SHARED)]
    assert IndexRenderer.render_all(headers).splitlines() == ["- shared/a [user] D", "- user/b [user] D"]
    assert IndexRenderer.render_all([]) == "(no memories)"


def test_diff_classifies_changes() -> None:
    kept, changed, removed = _header("kept"), _header("changed"), _header("removed")
    added = _header("added")
    before = snapshot([kept, changed, removed])
    after = snapshot([kept, _header("changed", description="New"), added])
    changes = diff(before, after, ignore=frozenset())
    assert [h.key.name for h in changes.added] == ["added"]
    assert [h.key.name for h in changes.updated] == ["changed"]
    assert changes.removed == [removed.key]
    assert not changes.is_empty()


def test_diff_ignores_listed_keys() -> None:
    before = snapshot([_header("changed"), _header("removed")])
    after = snapshot([_header("changed", description="New"), _header("added")])
    ignore = frozenset(MemoryKey(MemoryScope.USER, name) for name in ("changed", "removed", "added"))
    assert diff(before, after, ignore=ignore).is_empty()


def test_changes_render_marks_each_kind() -> None:
    changes = IndexChanges(
        added=[_header("a")],
        updated=[_header("b")],
        removed=[MemoryKey(MemoryScope.SHARED, "c")],
    )
    assert changes.render().splitlines() == [
        "- user/a [user] D  (new)",
        "- user/b [user] D  (changed)",
        "- shared/c  (deleted)",
    ]
    assert IndexChanges([], [], []).is_empty()
