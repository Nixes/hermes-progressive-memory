from __future__ import annotations

import pytest

from progressive_memory.models import (
    DESCRIPTION_MAX_LENGTH,
    NAME_MAX_LENGTH,
    InvalidMemoryError,
    validate_description,
    validate_name,
)


@pytest.mark.parametrize("name", ["a", "a-b", "prefers-terse-replies", "x1-2y", "a" * NAME_MAX_LENGTH])
def test_validate_name_accepts_kebab_case(name: str) -> None:
    assert validate_name(name) == name


@pytest.mark.parametrize(
    "name", ["", "A", "a_b", "-a", "a-", "a--b", "a b", "../etc", "a/b", "a.md", "a" * (NAME_MAX_LENGTH + 1)]
)
def test_validate_name_rejects_other_names(name: str) -> None:
    with pytest.raises(InvalidMemoryError, match="kebab-case"):
        validate_name(name)


def test_validate_description_collapses_whitespace() -> None:
    assert validate_description("  Two\n  lines\tand  spaces ") == "Two lines and spaces"


@pytest.mark.parametrize("description", ["", "   ", "\n\t"])
def test_validate_description_rejects_empty(description: str) -> None:
    with pytest.raises(InvalidMemoryError, match="empty"):
        validate_description(description)


def test_validate_description_enforces_length() -> None:
    assert validate_description("x" * DESCRIPTION_MAX_LENGTH)
    with pytest.raises(InvalidMemoryError, match="exceeds"):
        validate_description("x" * (DESCRIPTION_MAX_LENGTH + 1))
