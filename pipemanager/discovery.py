"""
Scan the data directory for .pipetags nodes.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Iterator


PIPETAGS_FILENAME = ".pipetags"


def find_nodes(root: str) -> Iterator[tuple[Path, dict]]:
    """Walk *root*, yield (dir_path, metadata) for every dir containing .pipetags."""
    for pipetags_file in Path(root).rglob(PIPETAGS_FILENAME):
        try:
            with open(pipetags_file, "rb") as fh:
                metadata = tomllib.load(fh)
            yield pipetags_file.parent, metadata
        except Exception:
            continue
