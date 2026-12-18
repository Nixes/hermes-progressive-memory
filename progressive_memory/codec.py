"""Serialisation of memory files: YAML frontmatter followed by a markdown body.

YAML is handled by ruamel.yaml, a pinned Hermes core dependency, so the plugin adds no packages.
"""

from __future__ import annotations

from datetime import date
from io import StringIO
from typing import Any, Protocol

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .models import (
    InvalidMemoryError,
    MemoryHeader,
    MemoryRecord,
    MemoryType,
    validate_description,
    validate_name,
)

_DELIMITER = "---"
_NEVER_FOLD = 2**31 - 1


class MemoryCodec(Protocol):
    def encode(self, record: MemoryRecord) -> str: ...

    def decode(self, text: str) -> MemoryRecord: ...


class YamlFrontmatterCodec:
    """Frontmatter codec on ruamel.yaml.

    Loading uses the base schema, so every scalar stays text: ``updated: 2026-12-18`` is not turned
    into a date and a name such as ``null`` or ``true`` is not turned into None or a bool; the
    header validators do the typing. Dumping uses the safe schema, which quotes any value that
    would otherwise read back as another type. ruamel.yaml instances are not thread-safe, so each
    call builds its own.
    """

    def encode(self, record: MemoryRecord) -> str:
        header = record.header
        fields: dict[str, str] = {
            "name": header.name,
            "description": header.description,
            "type": header.type.value,
            "updated": header.updated.isoformat(),
        }
        return f"{_DELIMITER}\n{self._dump(fields)}{_DELIMITER}\n\n{record.body.strip()}\n"

    def decode(self, text: str) -> MemoryRecord:
        frontmatter, body = _split(text)
        fields = self._load(frontmatter)
        try:
            header = MemoryHeader(
                name=validate_name(_text(fields, "name")),
                description=validate_description(_text(fields, "description")),
                type=MemoryType(_text(fields, "type")),
                updated=date.fromisoformat(_text(fields, "updated")),
            )
        except ValueError as invalid:  # includes InvalidMemoryError
            raise InvalidMemoryError(str(invalid)) from None
        return MemoryRecord(header=header, body=body)

    @staticmethod
    def _dump(fields: dict[str, str]) -> str:
        yaml = YAML(typ="safe", pure=True)
        yaml.default_flow_style = False
        yaml.allow_unicode = True
        yaml.width = _NEVER_FOLD  # folding long lines can alter quoted values on reload
        # Keep the field order above. ruamel.yaml types this attribute as None, hence the ignore.
        yaml.sort_base_mapping_type_on_output = False  # type: ignore[assignment]
        output = StringIO()
        yaml.dump(fields, output)
        return output.getvalue()

    @staticmethod
    def _load(frontmatter: str) -> dict[str, Any]:
        yaml = YAML(typ="base", pure=True)
        try:
            loaded: object = yaml.load(frontmatter)
        except YAMLError as error:
            raise InvalidMemoryError(f"malformed frontmatter: {error}") from None
        if not isinstance(loaded, dict):
            raise InvalidMemoryError("frontmatter is not a mapping")
        return {str(key): value for key, value in loaded.items()}


def _text(fields: dict[str, Any], key: str) -> str:
    value = fields.get(key)
    if value is None:
        raise InvalidMemoryError(f"frontmatter is missing '{key}'")
    if not isinstance(value, str):
        raise InvalidMemoryError(f"frontmatter '{key}' must be text")
    return value.strip()


def _split(text: str) -> tuple[str, str]:
    """Return (frontmatter, body). Tolerates a UTF-8 BOM and Windows line endings.

    Delimiters must start at the first column: an indented ``---`` is content of a block scalar.
    """
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").split("\n")
    if not lines or lines[0].rstrip() != _DELIMITER:
        raise InvalidMemoryError("file does not start with frontmatter")
    for end in range(1, len(lines)):
        if lines[end].rstrip() == _DELIMITER:
            return "\n".join(lines[1:end]), "\n".join(lines[end + 1 :]).strip()
    raise InvalidMemoryError("frontmatter is not closed")
