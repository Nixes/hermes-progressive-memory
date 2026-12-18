"""Provider configuration, stored at ``$HERMES_HOME/progressive-memory.json``."""

from __future__ import annotations

import functools
import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .fileio import atomic_write_text

logger = logging.getLogger(__name__)

CONFIG_FILE_NAME = "progressive-memory.json"

# The index limits follow Claude Code's limits for its MEMORY.md index: "the first 200 lines or
# 25KB of MEMORY.md, whichever comes first" (https://code.claude.com/docs/en/memory). The CLI
# (v2.1.318) defines them as 200 lines and 25000, and measures the size as JavaScript string length,
# that is in UTF-16 code units: characters, with characters outside the Basic Multilingual Plane
# (most emoji) counting twice. 25000, not 25600, and not bytes.
DEFAULT_INDEX_MAX_LINES = 200
DEFAULT_INDEX_MAX_CHARACTERS = 25_000
MIN_INDEX_LINES = 10
MIN_INDEX_CHARACTERS = 500
# The single character budget used before the two limits above; its value is ignored.
RETIRED_INDEX_KEY = "index_max_chars"


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    index_max_lines: int = DEFAULT_INDEX_MAX_LINES
    index_max_characters: int = DEFAULT_INDEX_MAX_CHARACTERS
    cron_writes: bool = False

    @classmethod
    def from_mapping(cls, values: dict[str, Any]) -> ProviderConfig:
        defaults = cls()
        if RETIRED_INDEX_KEY in values:
            _log_retired_index_key()
        return cls(
            index_max_lines=_as_limit(values, "index_max_lines", defaults.index_max_lines, MIN_INDEX_LINES),
            index_max_characters=_as_limit(
                values, "index_max_characters", defaults.index_max_characters, MIN_INDEX_CHARACTERS
            ),
            cron_writes=_as_bool(values.get("cron_writes", defaults.cron_writes)),
        )


@functools.cache
def _log_retired_index_key() -> None:
    """Once per process: the config is read on every gateway turn."""
    logger.warning(
        "Ignoring %s in %s; the index now uses index_max_lines and index_max_characters",
        RETIRED_INDEX_KEY,
        CONFIG_FILE_NAME,
    )


def _as_limit(values: dict[str, Any], key: str, default: int, minimum: int) -> int:
    value = values.get(key)
    if value is None:
        return default
    # bool is an int subclass; ``true`` is a mistake, not a limit of one.
    if not isinstance(value, bool):
        try:
            return max(minimum, int(value))
        except (TypeError, ValueError, OverflowError):
            pass
    logger.warning("Ignoring invalid %s %r; using %d", key, value, default)
    return default


def _as_bool(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def config_path(hermes_home: Path) -> Path:
    return hermes_home / CONFIG_FILE_NAME


def load_config(hermes_home: Path) -> ProviderConfig:
    path = config_path(hermes_home)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ProviderConfig()
    except (OSError, ValueError) as error:  # ValueError covers bad JSON and bad UTF-8
        logger.warning("Ignoring unreadable %s: %s", path, error)
        return ProviderConfig()
    if not isinstance(raw, dict):
        logger.warning("Ignoring %s: expected a JSON object", path)
        return ProviderConfig()
    return ProviderConfig.from_mapping(raw)


def save_config(hermes_home: Path, config: ProviderConfig) -> None:
    atomic_write_text(config_path(hermes_home), json.dumps(asdict(config), indent=2))


CONFIG_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "index_max_lines",
        "description": "Most lines of memory index in the system prompt, the overflow note included",
        "type": "integer",
        "default": DEFAULT_INDEX_MAX_LINES,
        "minimum": MIN_INDEX_LINES,
    },
    {
        "key": "index_max_characters",
        "description": "Most characters of memory index in the system prompt, the overflow note included",
        "type": "integer",
        "default": DEFAULT_INDEX_MAX_CHARACTERS,
        "minimum": MIN_INDEX_CHARACTERS,
    },
    {
        "key": "cron_writes",
        "description": "Allow scheduled (cron) runs to write memories",
        "type": "boolean",
        "default": False,
    },
]
