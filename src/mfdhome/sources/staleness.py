"""Marking stale entities unavailable before render (render itself reads no clock)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from mfdhome.model.state import StalePolicy, StateSnapshot

STALE_STATE = "unavailable"


def _reports(state: StateSnapshot, policy: StalePolicy) -> dict[str, datetime | None]:
    """Each entity's report time; a group's members all take its latest available one."""
    reports = {entity_id: entity.reported for entity_id, entity in state.items()}
    for members in policy.groups:
        times = [
            e.reported
            for m in members
            if (e := state.get(m)) is not None and e.available and e.reported is not None
        ]
        for m in members & state.keys():
            reports[m] = max(times, default=reports[m])
    return reports


def mark_stale(state: StateSnapshot, policy: StalePolicy, now: datetime) -> StateSnapshot:
    """A copy of ``state`` with entities unreported for longer than their limit unavailable.

    Entities without a report time are never stale. Stale entities keep their
    attributes, with ``mfd_stale`` set so pages could show why data is missing.
    """
    out = dict(state)
    reports = _reports(state, policy)
    for entity_id, entity in state.items():
        limit, reported = policy.limit(entity_id), reports[entity_id]
        if limit is None or reported is None or now - reported <= limit:
            continue
        out[entity_id] = replace(
            entity, state=STALE_STATE, attributes={**entity.attributes, "mfd_stale": True}
        )
    return out
