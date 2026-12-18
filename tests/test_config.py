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
    MIN_INDEX_CHARS,
    ProviderConfig,
    config_path,
    load_config,
    save_config,
)


def test_defaults_when_no_file(tmp_path: Path) -> None:
    assert load_config(tmp_path) == ProviderConfig()


def test_save_then_load_round_trips(tmp_path: Path) -> None:
    config = ProviderConfig(index_max_chars=1234, cron_writes=True)
    save_config(tmp_path / "nested", config)
    assert load_config(tmp_path / "nested") == config
    assert json.loads(config_path(tmp_path / "nested").read_text(encoding="utf-8")) == asdict(config)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"{not json", "Ignoring unreadable"),
        (b'{"index_max_chars": "caf\xe9"}', "Ignoring unreadable"),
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


@pytest.mark.parametrize("value", [False, True, float("inf"), float("nan"), "lots", [8000]])
def test_invalid_index_budget_falls_back_with_a_warning(
    value: object, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert ProviderConfig.from_mapping({"index_max_chars": value}) == ProviderConfig()
    assert "Ignoring invalid index_max_chars" in caplog.text


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, ProviderConfig()),
        ({"index_max_chars": "2000"}, ProviderConfig(index_max_chars=2000)),
        ({"index_max_chars": 10}, ProviderConfig(index_max_chars=MIN_INDEX_CHARS)),
        ({"index_max_chars": "lots"}, ProviderConfig()),
        ({"index_max_chars": None}, ProviderConfig()),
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
