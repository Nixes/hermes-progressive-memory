"""Provider configuration, stored at ``$HERMES_HOME/progressive-memory.json``."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .fileio import atomic_write_text

logger = logging.getLogger(__name__)

CONFIG_FILE_NAME = "progressive-memory.json"
MIN_INDEX_CHARS = 500


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    index_max_chars: int = 8000
    cron_writes: bool = False

    @classmethod
    def from_mapping(cls, values: dict[str, Any]) -> ProviderConfig:
        defaults = cls()
        try:
            index_max_chars = max(
                MIN_INDEX_CHARS, int(values.get("index_max_chars", defaults.index_max_chars))
            )
        except (TypeError, ValueError):
            index_max_chars = defaults.index_max_chars
        return cls(
            index_max_chars=index_max_chars,
            cron_writes=_as_bool(values.get("cron_writes", defaults.cron_writes)),
        )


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
    except (OSError, json.JSONDecodeError) as error:
        logger.warning("Ignoring unreadable %s: %s", path, error)
        return ProviderConfig()
    return ProviderConfig.from_mapping(raw if isinstance(raw, dict) else {})


def save_config(hermes_home: Path, config: ProviderConfig) -> None:
    atomic_write_text(config_path(hermes_home), json.dumps(asdict(config), indent=2))


_DEFAULTS = ProviderConfig()

CONFIG_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "index_max_chars",
        "description": "Character budget for the index injected into the system prompt",
        "type": "integer",
        "default": _DEFAULTS.index_max_chars,
        "minimum": MIN_INDEX_CHARS,
    },
    {
        "key": "cron_writes",
        "description": "Allow scheduled (cron) runs to write memories",
        "type": "boolean",
        "default": _DEFAULTS.cron_writes,
    },
]
