"""Recorded states: what Home Assistant's entities read over a stretch of time."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from mfdhome.model.state import EntityState

#: A state, and when the entity took it. It lasts until the entity's next change.
type Change = tuple[datetime, EntityState]


@dataclass(frozen=True)
class Recording:
    """Each entity's changes from ``start`` to ``end``, oldest first, under its snapshot
    key. The first is normally the state it already had at ``start``."""

    start: datetime
    end: datetime
    changes: Mapping[str, tuple[Change, ...]] = field(default_factory=dict)

    def until(self, end: datetime) -> Recording:
        """The recording as it stood at ``end`` (itself, when it ends before)."""
        if end >= self.end:
            return self
        cut = {k: tuple(c for c in v if c[0] <= end) for k, v in self.changes.items()}
        return Recording(self.start, end, cut)
