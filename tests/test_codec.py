from __future__ import annotations

from datetime import date

import pytest

from progressive_memory.codec import YamlFrontmatterCodec
from progressive_memory.models import InvalidMemoryError, MemoryType
from tests.support import record

codec = YamlFrontmatterCodec()


@pytest.mark.parametrize("name", ["null", "true", "yes", "no", "on", "1", "1e3", "a"])
def test_round_trips_names_yaml_could_misread(name: str) -> None:
    original = record(name)
    assert codec.decode(codec.encode(original)) == original


@pytest.mark.parametrize(
    "description",
    [
        "true",
        "null",
        "2026-12-18",
        "Key: value # not a comment",
        "Unicode: naïve café — 日本語",
        "Quotes 'single' and \"double\" and \\ backslash",
        "x" * 200,
    ],
)
def test_round_trips_awkward_descriptions(description: str) -> None:
    original = record(description=description)
    assert codec.decode(codec.encode(original)) == original


def test_round_trips_body_containing_delimiter_lines() -> None:
    original = record(body="Before\n\n---\n\nAfter the delimiter")
    assert codec.decode(codec.encode(original)) == original


def test_encode_writes_fields_in_fixed_order_and_quotes_the_date() -> None:
    text = codec.encode(record("a-memory", memory_type=MemoryType.FEEDBACK))
    assert text.splitlines()[:6] == [
        "---",
        "name: a-memory",
        "description: A description",
        "type: feedback",
        "updated: '2026-12-18'",
        "---",
    ]
    assert text.endswith("\n\nBody text\n")


def test_decode_accepts_hand_edited_files() -> None:
    text = (
        "\ufeff---\r\n"
        "name: hand-edited\r\n"
        "description: >\r\n"
        "  A folded\r\n"
        "  description\r\n"
        "type: project\r\n"
        "updated: 2026-12-01\r\n"
        "extra: [ignored, list]\r\n"
        "---\r\n"
        "\r\n"
        "Body text\r\n"
    )
    decoded = codec.decode(text)
    assert decoded.header.name == "hand-edited"
    assert decoded.header.description == "A folded description"
    assert decoded.header.type is MemoryType.PROJECT
    assert decoded.header.updated == date(2026, 12, 1)
    assert decoded.body == "Body text"


def test_indented_delimiter_inside_a_block_scalar_does_not_close_the_frontmatter() -> None:
    text = (
        "---\nname: x\ndescription: |\n  first line\n  ---\n  after the dashes\n"
        "type: user\nupdated: 2026-01-01\n---\n\nBody\n"
    )
    decoded = codec.decode(text)
    assert decoded.header.description == "first line --- after the dashes"
    assert decoded.body == "Body"


_VALID_FIELDS = "name: x\ndescription: d\ntype: user\nupdated: 2026-01-01\n"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("hello", "does not start with frontmatter"),
        ("", "does not start with frontmatter"),
        ("---\nname: x\n", "not closed"),
        ("---\nname: [x\n---\n", "malformed frontmatter"),
        ("---\n- a\n- b\n---\n", "not a mapping"),
        ("---\n---\n", "not a mapping"),
        ("---\nname: {a: b}\ndescription: d\ntype: user\nupdated: 2026-01-01\n---\n", "'name' must be text"),
        ("---\nname: x\n---\n", "missing 'description'"),
        (f"---\n{_VALID_FIELDS.replace('type: user', 'type: other')}---\n", "not a valid MemoryType"),
        (f"---\n{_VALID_FIELDS.replace('2026-01-01', 'soon')}---\n", "Invalid isoformat"),
        (f"---\n{_VALID_FIELDS.replace('name: x', 'name: Bad_Name')}---\n", "kebab-case"),
    ],
)
def test_decode_rejects_invalid_files(text: str, message: str) -> None:
    with pytest.raises(InvalidMemoryError, match=message):
        codec.decode(text)
