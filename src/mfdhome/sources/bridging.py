"""Bridging zero readings: integrations that poll faster than a device refreshes its
counters (a switch port's rate) report 0 on every other poll."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta

from mfdhome.conditions.values import as_number
from mfdhome.model.state import StateSnapshot

#: entity_id -> its last non-zero state and when it was reported.
type Bridges = Mapping[str, tuple[str, datetime]]


def bridge_zeros(
    state: StateSnapshot, limits: Mapping[str, timedelta], last: Bridges, now: datetime
) -> tuple[StateSnapshot, dict[str, tuple[str, datetime]]]:
    """``state`` with each listed entity's reading of exactly 0 replaced by its last
    non-zero reading while that is within the entity's limit, and the updated
    memory of non-zero readings (pass it back in next time).

    A non-zero reading is remembered with its report time (``now`` if unknown); a
    real drop to 0 shows once the limit has passed since it.
    """
    out, memory = dict(state), dict(last)
    for entity_id, limit in limits.items():
        entity = state.get(entity_id)
        number = None if entity is None or not entity.available else as_number(entity.state)
        if entity is None or number is None:
            continue
        if number != 0:
            memory[entity_id] = (entity.state, entity.reported or now)
        elif (kept := memory.get(entity_id)) is not None and now - kept[1] <= limit:
            out[entity_id] = replace(entity, state=kept[0])
    return out, memory
