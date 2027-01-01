"""Where installed themes came from, kept beside the user themes folder.

A theme copied in by hand has no record. Neither, in effect, has one that was swapped by
hand later: the record only counts while the version still matches.

The file is created by the first install and never deleted, so without it Dashb has not
run before.
"""

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Optional

FILE_NAME = "installed-themes.json"


@dataclass(frozen=True)
class Record:
    version: str
    sha256: str
    # The registry's address and name, or empty for a zip file.
    registry: str = ""
    registry_name: str = ""


def _path(theme_root: Path) -> Path:
    return theme_root.parent / FILE_NAME


def has_records(theme_root: Path) -> bool:
    return _path(theme_root).exists()


def read_records(theme_root: Path) -> Dict[str, Record]:
    try:
        data = json.loads(_path(theme_root).read_text(encoding="utf-8"))
        return {theme_id: Record(**fields) for theme_id, fields in data.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def write_record(theme_root: Path, theme_id: str, record: Optional[Record]) -> None:
    """Save a theme's record, or drop it with None."""
    records = read_records(theme_root)
    records.pop(theme_id, None)
    if record:
        records[theme_id] = record
    path = _path(theme_root)
    incoming = path.with_suffix(".tmp")
    text = json.dumps({key: asdict(value) for key, value in records.items()}, indent=2)
    incoming.write_text(text, encoding="utf-8")
    for attempt in range(5):
        try:
            os.replace(incoming, path)
            return
        except PermissionError:
            # Windows refuses while the server happens to be reading the file.
            if attempt == 4:
                raise
            time.sleep(0.05)
