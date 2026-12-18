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


class IndexRenderer:
    """Renders one line per memory, most recently updated first, within a character budget."""

    def __init__(self, max_chars: int, overflow_hint: str) -> None:
        self._max_chars = max_chars
        self._overflow_hint = overflow_hint

    def render(self, headers: Iterable[MemoryHeader]) -> str:
        ordered = sorted(headers, key=lambda header: (header.updated, header.name), reverse=True)
        if not ordered:
            return "(no memories saved yet)"
        lines: list[str] = []
        used = 0
        for header in ordered:
            line = _line(header)
            if used + len(line) + 1 > self._max_chars:
                hidden = len(ordered) - len(lines)
                lines.append(f"... {hidden} older entries not shown. {self._overflow_hint}")
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines)

    @staticmethod
    def render_all(headers: Iterable[MemoryHeader]) -> str:
        lines = [_line(header) for header in sorted(headers, key=lambda header: header.name)]
        return "\n".join(lines) if lines else "(no memories)"


@dataclass(frozen=True, slots=True)
class IndexChanges:
    added: list[MemoryHeader]
    updated: list[MemoryHeader]
    removed: list[str]

    def is_empty(self) -> bool:
        return not (self.added or self.updated or self.removed)

    def render(self) -> str:
        lines = [_line(header) + "  (new)" for header in self.added]
        lines += [_line(header) + "  (changed)" for header in self.updated]
        lines += [f"- {name}  (deleted)" for name in self.removed]
        return "\n".join(lines)


def diff(before: IndexSnapshot, after: IndexSnapshot, ignore: frozenset[str]) -> IndexChanges:
    return IndexChanges(
        added=[header for name, header in after.items() if name not in before and name not in ignore],
        updated=[
            header
            for name, header in after.items()
            if name in before and before[name] != header and name not in ignore
        ],
        removed=[name for name in before if name not in after and name not in ignore],
    )
