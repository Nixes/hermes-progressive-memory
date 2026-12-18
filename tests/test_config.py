from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from progressive_memory.config import (
    CONFIG_SCHEMA,
    MIN_INDEX_CHARACTERS,
    MIN_INDEX_LINES,
    ProviderConfig,
    _log_retired_index_key,
    config_path,
    load_config,
    save_config,
)


def test_defaults_when_no_file(tmp_path: Path) -> None:
    assert load_config(tmp_path) == ProviderConfig()


def test_save_then_load_round_trips(tmp_path: Path) -> None:
    config = ProviderConfig(index_max_lines=50, index_max_characters=1234, cron_writes=True)
    save_config(tmp_path / "nested", config)
    assert load_config(tmp_path / "nested") == config
    assert json.loads(config_path(tmp_path / "nested").read_text(encoding="utf-8")) == asdict(config)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"{not json", "Ignoring unreadable"),
        (b'{"index_max_lines": "caf\xe9"}', "Ignoring unreadable"),
        (b"[1, 2]", "expected a JSON object"),
        (b'"text"', "expected a JSON object"),
    ],
)
def test_unusable_file_falls_back_to_defaults(
    tmp_path: Path, content: bytes, message: str, caplog: pytest.LogCaptureFixture
) -> None:
    config_path(tmp_path).write_bytes(content)
    with caplog.at_level(logging.WARNING):
        assert load_config(tmp_path) == ProviderConfig()
    assert message in caplog.text


@pytest.mark.parametrize("key", ["index_max_lines", "index_max_characters"])
@pytest.mark.parametrize("value", [False, True, float("inf"), float("nan"), "lots", [8000]])
def test_invalid_index_limits_fall_back_with_a_warning(
    key: str, value: object, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert ProviderConfig.from_mapping({key: value}) == ProviderConfig()
    assert f"Ignoring invalid {key}" in caplog.text


def test_defaults_follow_claude_code() -> None:
    assert (ProviderConfig().index_max_lines, ProviderConfig().index_max_characters) == (200, 25_000)


def test_retired_budget_is_ignored_with_one_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    _log_retired_index_key.cache_clear()
    config_path(tmp_path).write_text('{"index_max_chars": 900}', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert load_config(tmp_path) == ProviderConfig()
        assert load_config(tmp_path) == ProviderConfig()
    assert caplog.text.count("Ignoring index_max_chars") == 1
    _log_retired_index_key.cache_clear()


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, ProviderConfig()),
        ({"index_max_characters": "2000"}, ProviderConfig(index_max_characters=2000)),
        ({"index_max_characters": 10}, ProviderConfig(index_max_characters=MIN_INDEX_CHARACTERS)),
        ({"index_max_characters": None}, ProviderConfig()),
        ({"index_max_lines": "50"}, ProviderConfig(index_max_lines=50)),
        ({"index_max_lines": 50.9}, ProviderConfig(index_max_lines=50)),
        ({"index_max_lines": 1}, ProviderConfig(index_max_lines=MIN_INDEX_LINES)),
        ({"index_max_lines": None}, ProviderConfig()),
        ({"cron_writes": "yes"}, ProviderConfig(cron_writes=True)),
        ({"cron_writes": "off"}, ProviderConfig(cron_writes=False)),
        ({"cron_writes": 1}, ProviderConfig(cron_writes=True)),
        ({"shared_writable": False, "unknown": "ignored"}, ProviderConfig()),
    ],
)
def test_from_mapping_coerces_values(values: dict[str, Any], expected: ProviderConfig) -> None:
    assert ProviderConfig.from_mapping(values) == expected


def test_failed_save_leaves_no_temporary_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(src: str, dst: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        save_config(tmp_path, ProviderConfig())
    assert list(tmp_path.iterdir()) == []


def test_schema_defaults_match_the_dataclass() -> None:
    defaults = asdict(ProviderConfig())
    assert {field["key"]: field["default"] for field in CONFIG_SCHEMA} == defaults
