"""
Queue item data model for pipeline execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class QueueItem:
    name: str          # scripts.toml key
    script: str        # resolved executable path
    args: list[str]    # positional args; empty string = user must fill
    detach: bool = False

    @property
    def label(self) -> str:
        return self.name
