"""Rendering of the memory index and of index changes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .models import MemoryHeader

IndexSnapshot = Mapping[str, MemoryHeader]


def snapshot(headers: Iterable[MemoryHeader]) -> dict[str, MemoryHeader]:
    return {header.name: header for header in headers}


def _line(header: MemoryHeader) -> str:
    return f"- {header.name} [{header.type.value}] {header.description}"


@dataclass(frozen=True, slots=True)
class IndexChanges:
    added: list[MemoryHeader]
    updated: list[MemoryHeader]
    removed: list[str]

    def is_empty(self) -> bool:
        return not (self.added or self.updated or self.removed)

    def lines(self) -> list[str]:
        lines = [_line(header) + "  (new)" for header in self.added]
        lines += [_line(header) + "  (changed)" for header in self.updated]
        lines += [f"- {name}  (deleted)" for name in self.removed]
        return lines


def text_size(text: str) -> int:
    """Size in UTF-16 code units, as Claude Code measures its MEMORY.md index (see config.py)."""
    return len(text.encode("utf-16-le")) // 2


class IndexRenderer:
    """Renders the index and index changes within a line limit and a size limit, whichever is
    reached first. The overflow note counts towards both."""

    def __init__(self, max_lines: int, max_characters: int, overflow_hint: str) -> None:
        self._max_lines = max_lines
        self._max_characters = max_characters
        self._overflow_hint = overflow_hint

    def render(self, headers: Iterable[MemoryHeader]) -> str:
        """One line per memory, most recently updated first."""
        ordered = sorted(headers, key=lambda header: (header.updated, header.name), reverse=True)
        if not ordered:
            return "(no memories saved yet)"
        return self._fit([_line(header) for header in ordered], "older entries")

    def render_changes(self, changes: IndexChanges) -> str:
        return self._fit(changes.lines(), "more changes")

    @staticmethod
    def render_all(headers: Iterable[MemoryHeader]) -> str:
        lines = [_line(header) for header in sorted(headers, key=lambda header: header.name)]
        return "\n".join(lines) if lines else "(no memories)"

    def _fit(self, lines: list[str], hidden_label: str) -> str:
        """All of ``lines`` if they fit; otherwise the longest prefix that still fits together
        with a note on how many were left out. Lines are joined by one newline each."""
        if self._fits(len(lines), sum(map(text_size, lines)) + len(lines) - 1):
            return "\n".join(lines)
        sizes = [text_size(line) + 1 for line in lines]  # each shown line plus its newline
        shown = min(len(lines), self._max_lines - 1)
        used = sum(sizes[:shown])
        while True:
            note = f"... {len(lines) - shown} {hidden_label} not shown. {self._overflow_hint}"
            if shown == 0 or self._fits(shown + 1, used + text_size(note)):
                return "\n".join([*lines[:shown], note])
            shown -= 1
            used -= sizes[shown]

    def _fits(self, line_count: int, size: int) -> bool:
        return line_count <= self._max_lines and size <= self._max_characters


def diff(before: IndexSnapshot, after: IndexSnapshot) -> IndexChanges:
    return IndexChanges(
        added=[header for name, header in after.items() if name not in before],
        updated=[header for name, header in after.items() if name in before and before[name] != header],
        removed=[name for name in before if name not in after],
    )
