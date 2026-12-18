"""Domain types for progressive-disclosure memory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
NAME_MAX_LENGTH = 64
DESCRIPTION_MAX_LENGTH = 200


class MemoryType(StrEnum):
    USER = "user"
    FEEDBACK = "feedback"
    PROJECT = "project"
    REFERENCE = "reference"


class MemoryScope(StrEnum):
    USER = "user"
    SHARED = "shared"


class InvalidMemoryError(ValueError):
    """A memory name or header field violates the schema."""


def validate_name(name: str) -> str:
    if len(name) > NAME_MAX_LENGTH or not NAME_PATTERN.fullmatch(name):
        raise InvalidMemoryError(
            f"name must be kebab-case [a-z0-9-], at most {NAME_MAX_LENGTH} characters: {name!r}"
        )
    return name


def validate_description(description: str) -> str:
    cleaned = " ".join(description.split())
    if not cleaned:
        raise InvalidMemoryError("description must not be empty")
    if len(cleaned) > DESCRIPTION_MAX_LENGTH:
        raise InvalidMemoryError(f"description exceeds {DESCRIPTION_MAX_LENGTH} characters")
    return cleaned


@dataclass(frozen=True, slots=True)
class MemoryKey:
    scope: MemoryScope
    name: str


@dataclass(frozen=True, slots=True)
class MemoryHeader:
    """The part of a memory that appears in the index."""

    key: MemoryKey
    description: str
    type: MemoryType
    updated: date


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    header: MemoryHeader
    body: str
