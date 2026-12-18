from __future__ import annotations

from datetime import date

import pytest

from progressive_memory.index import IndexChanges, IndexRenderer, diff, snapshot, text_size
from progressive_memory.models import MemoryHeader, MemoryType
from tests.support import record

HINT = "Call pmem_index."


def _header(name: str, *, day: int = 1, description: str = "D") -> MemoryHeader:
    return record(name, updated=date(2026, 12, day), description=description).header


def test_snapshot_keys_headers_by_name() -> None:
    header = _header("a")
    assert snapshot([header]) == {"a": header}


def test_render_reports_an_empty_index() -> None:
    assert IndexRenderer(200, 1000, HINT).render([]) == "(no memories saved yet)"


def test_render_lists_most_recent_first() -> None:
    rendered = IndexRenderer(200, 1000, HINT).render(
        [_header("old", day=1), _header("new", day=3), _header("middle", day=2)]
    )
    assert rendered.splitlines() == ["- new [user] D", "- middle [user] D", "- old [user] D"]


def test_render_breaks_date_ties_by_name() -> None:
    assert IndexRenderer(200, 1000, HINT).render([_header("a"), _header("b")]).splitlines() == [
        "- b [user] D",
        "- a [user] D",
    ]


def test_render_includes_type_and_description() -> None:
    header = record("tone", memory_type=MemoryType.FEEDBACK, description="Keep it formal").header
    assert IndexRenderer(200, 1000, HINT).render([header]) == "- tone [feedback] Keep it formal"


def _ten_headers(description: str = "D") -> list[MemoryHeader]:
    return [_header(f"memory-{day}", day=day, description=description) for day in range(1, 11)]


def test_line_limit_cuts_the_index() -> None:
    lines = IndexRenderer(4, 10_000, HINT).render(_ten_headers()).splitlines()
    assert lines == [
        "- memory-10 [user] D",
        "- memory-9 [user] D",
        "- memory-8 [user] D",
        f"... 7 older entries not shown. {HINT}",
    ]


def test_size_limit_cuts_first_when_lines_are_long() -> None:
    headers = _ten_headers(description="x" * 80)
    rendered = IndexRenderer(200, 300, HINT).render(headers)
    lines = rendered.splitlines()
    assert lines[:2] == [f"- memory-10 [user] {'x' * 80}", f"- memory-9 [user] {'x' * 80}"]
    assert lines[2] == f"... 8 older entries not shown. {HINT}"
    assert text_size(rendered) <= 300


def test_everything_is_shown_when_it_fits_exactly() -> None:
    headers = _ten_headers()
    full = "\n".join(f"- memory-{day} [user] D" for day in range(10, 0, -1))
    assert IndexRenderer(10, text_size(full), HINT).render(headers) == full


@pytest.mark.parametrize(("max_lines", "max_characters"), [(2, 10_000), (10, 120), (3, 90), (200, 500)])
def test_the_overflow_note_always_fits(max_lines: int, max_characters: int) -> None:
    headers = [_header(f"memory-{n}", description="d" * 30) for n in range(150)]
    rendered = IndexRenderer(max_lines, max_characters, HINT).render(headers)
    assert rendered.endswith(HINT)
    assert len(rendered.splitlines()) <= max_lines
    assert text_size(rendered) <= max_characters


def test_only_the_note_is_left_when_nothing_else_fits() -> None:
    rendered = IndexRenderer(1, 10, HINT).render(_ten_headers())
    assert rendered == f"... 10 older entries not shown. {HINT}"


def test_size_is_measured_in_utf16_code_units() -> None:
    assert text_size("abc") == 3
    assert text_size("caf\u00e9") == 4
    assert text_size("\U0001f600") == 2  # outside the Basic Multilingual Plane: two code units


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
    changes = diff(before, after)
    assert [h.name for h in changes.added] == ["added"]
    assert [h.name for h in changes.updated] == ["changed"]
    assert changes.removed == ["removed"]
    assert not changes.is_empty()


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
    lines = IndexRenderer(3, 10_000, HINT).render_changes(changes).splitlines()
    assert lines == [
        "- memory-0 [user] D  (new)",
        "- memory-1 [user] D  (new)",
        f"... 8 more changes not shown. {HINT}",
    ]
    rendered = IndexRenderer(200, 100, HINT).render_changes(changes)
    assert rendered.endswith(HINT)
    assert text_size(rendered) <= 100
