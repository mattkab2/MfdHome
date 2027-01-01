"""Recorded states: what Home Assistant's entities read over a stretch of time."""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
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


def thinned(
    recording: Recording, keys: Collection[str], start: datetime, end: datetime, columns: int
) -> Recording:
    """``recording`` with the changes of ``keys`` thinned between ``start`` and ``end``:
    in each of ``columns`` stretches of time, numbers keep the first, the lowest, the
    highest and the last. Everything that isn't a number stays, as does what
    follows it."""
    width = (end - start) / columns

    def thin(changes: tuple[Change, ...]) -> tuple[Change, ...]:
        out: list[Change] = []
        column: list[tuple[float, Change]] = []
        current: int | None = None

        def flush() -> None:
            keep = [column[0], min(column, key=_number), max(column, key=_number), column[-1]]
            out.extend(c for c in (change for _, change in column) if any(c is k[1] for k in keep))
            column.clear()

        for change in changes:
            try:
                number = float(change[1].state)
            except ValueError:
                number = math.nan
            index = (change[0] - start) // width
            if column and (index != current or math.isnan(number)):
                flush()
            if math.isnan(number):
                out.append(change)
            else:
                column.append((number, change))
                current = index
        if column:
            flush()
        return tuple(out)

    changes = {k: thin(v) if k in keys else v for k, v in recording.changes.items()}
    return Recording(recording.start, recording.end, changes)


def _number(item: tuple[float, Change]) -> float:
    return item[0]
