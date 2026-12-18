from __future__ import annotations

from datetime import date

from progressive_memory.index import IndexChanges, IndexRenderer, diff, snapshot
from progressive_memory.models import MemoryHeader, MemoryType
from tests.support import record

HINT = "Call pmem_index."


def _header(name: str, *, day: int = 1, description: str = "D") -> MemoryHeader:
    return record(name, updated=date(2026, 12, day), description=description).header


def test_snapshot_keys_headers_by_name() -> None:
    header = _header("a")
    assert snapshot([header]) == {"a": header}


def test_render_reports_an_empty_index() -> None:
    assert IndexRenderer(1000, HINT).render([]) == "(no memories saved yet)"


def test_render_lists_most_recent_first() -> None:
    rendered = IndexRenderer(1000, HINT).render(
        [_header("old", day=1), _header("new", day=3), _header("middle", day=2)]
    )
    assert rendered.splitlines() == ["- new [user] D", "- middle [user] D", "- old [user] D"]


def test_render_breaks_date_ties_by_name() -> None:
    assert IndexRenderer(1000, HINT).render([_header("a"), _header("b")]).splitlines() == [
        "- b [user] D",
        "- a [user] D",
    ]


def test_render_includes_type_and_description() -> None:
    header = record("tone", memory_type=MemoryType.FEEDBACK, description="Keep it formal").header
    assert IndexRenderer(1000, HINT).render([header]) == "- tone [feedback] Keep it formal"


def test_render_truncates_to_budget_with_a_hint() -> None:
    headers = [_header(f"memory-{day}", day=day) for day in range(1, 11)]
    line_length = len("- memory-10 [user] D") + 1
    lines = IndexRenderer(line_length * 3, HINT).render(headers).splitlines()
    assert lines[:3] == ["- memory-10 [user] D", "- memory-9 [user] D", "- memory-8 [user] D"]
    assert lines[3] == f"... 7 older entries not shown. {HINT}"


def test_render_all_is_sorted_by_name_without_budget() -> None:
    assert IndexRenderer.render_all([_header("b"), _header("a")]).splitlines() == [
        "- a [user] D",
        "- b [user] D",
    ]
    assert IndexRenderer.render_all([]) == "(no memories)"


def test_diff_classifies_changes() -> None:
    kept, changed, removed, added = _header("kept"), _header("changed"), _header("removed"), _header("added")
    before = snapshot([kept, changed, removed])
    after = snapshot([kept, _header("changed", description="New"), added])
    changes = diff(before, after, ignore=frozenset())
    assert [h.name for h in changes.added] == ["added"]
    assert [h.name for h in changes.updated] == ["changed"]
    assert changes.removed == ["removed"]
    assert not changes.is_empty()


def test_diff_ignores_listed_names() -> None:
    before = snapshot([_header("changed"), _header("removed")])
    after = snapshot([_header("changed", description="New"), _header("added")])
    assert diff(before, after, ignore=frozenset({"changed", "removed", "added"})).is_empty()


def test_change_lines_mark_each_kind() -> None:
    changes = IndexChanges(added=[_header("a")], updated=[_header("b")], removed=["c"])
    assert changes.lines() == [
        "- a [user] D  (new)",
        "- b [user] D  (changed)",
        "- c  (deleted)",
    ]
    assert IndexChanges([], [], []).is_empty()


def test_render_changes_uses_the_budget() -> None:
    changes = IndexChanges(added=[_header(f"memory-{n}") for n in range(10)], updated=[], removed=[])
    line_length = len("- memory-0 [user] D  (new)") + 1
    lines = IndexRenderer(line_length * 2, HINT).render_changes(changes).splitlines()
    assert lines == [
        "- memory-0 [user] D  (new)",
        "- memory-1 [user] D  (new)",
        f"... 8 more changes not shown. {HINT}",
    ]
