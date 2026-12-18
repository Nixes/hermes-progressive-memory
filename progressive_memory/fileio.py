"""Atomic file writes shared by the memory store, the configuration and the session state."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Never the suffix of a file anything lists, so a reader can never pick up a half-written file.
_TEMPORARY_SUFFIX = ".partial"


def atomic_write_text(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` so readers see the old file or the new one, never a mix."""
    path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=_TEMPORARY_SUFFIX)
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
