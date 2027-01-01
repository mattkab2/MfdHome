"""A stand-in for Home Assistant's recorder when states come from a file or a
scenario: it remembers what the states were while the server ran."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta

from mfdhome.model.recording import Change, Recording
from mfdhome.model.state import EntityState, StateSnapshot

#: How long changes are kept: the longest chart, with room for a hold.
KEEP = timedelta(hours=30)


class StateRecorder:
    """Every entity's changes since the first :meth:`observe`, for :data:`KEEP`."""

    def __init__(self) -> None:
        self._since: datetime | None = None
        self._changes: dict[str, list[Change]] = {}

    def observe(self, states: StateSnapshot, now: datetime) -> None:
        """Note what changed by ``now``; an entity that is gone becomes unavailable."""
        self._since = self._since or now
        gone = {k: EntityState("unavailable") for k in self._changes if k not in states}
        for entity_id, state in {**states, **gone}.items():
            changes = self._changes.setdefault(entity_id, [])
            last = changes[-1][1] if changes else None
            if last and (last.state, last.attributes) == (state.state, state.attributes):
                continue
            changes.append((now, state))
            while len(changes) > 1 and changes[1][0] < now - KEEP:
                del changes[0]

    async def history(
        self, entities: Mapping[str, frozenset[str]], start: datetime, end: datetime
    ) -> Recording:
        """``entities``' changes from ``start``, or from when recording began."""
        begin = max(start, self._since or end)
        changes = {}
        for entity_id in entities:
            kept = [c for c in self._changes.get(entity_id, ()) if c[0] <= end]
            before = [s for at, s in kept if at <= begin][-1:]
            rest = [c for c in kept if c[0] > begin]
            changes[entity_id] = (*((begin, s) for s in before), *rest)
        return Recording(begin, end, changes)
