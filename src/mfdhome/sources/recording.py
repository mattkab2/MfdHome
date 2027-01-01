"""Recordings as JSON files, and from Home Assistant's history."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mfdhome.model.recording import Change, Recording
from mfdhome.model.state import EntityState

#: Attributes kept once per entity: what names it and gives its unit.
ENTITY_ATTRIBUTES = ("friendly_name", "unit_of_measurement", "device_class")


def changes_from_ha(
    rows: Iterable[Mapping[str, Any]],
    entity: Mapping[str, Any],
    attributes: Collection[str],
    start: datetime,
) -> tuple[Change, ...]:
    """One entity's changes from a ``history/history_during_period`` result, whose rows
    hold a state (``s``), attributes (``a``) and a time in seconds (``lu``).

    ``entity`` is the entity's attributes now, for its name and unit; of each row's
    own, only ``attributes`` are kept. Times before ``start`` become ``start``.
    """
    base = {k: entity[k] for k in ENTITY_ATTRIBUTES if k in entity}
    out = []
    for row in rows:
        when = row.get("lu", row.get("lc"))
        if not isinstance(when, int | float):
            continue
        at = max(datetime.fromtimestamp(when, UTC), start)
        own = {k: v for k, v in (row.get("a") or {}).items() if k in attributes}
        out.append((at, EntityState(str(row.get("s", "unknown")), {**base, **own}, at)))
    return tuple(sorted(out, key=lambda change: change[0]))


def to_json(recording: Recording) -> dict[str, Any]:
    """``recording`` as the file format: each entity's fixed attributes, and its
    changes as ``[time, state]``, or ``[time, state, attributes]`` with others."""
    entities = {}
    for entity_id, changes in sorted(recording.changes.items()):
        fixed = {
            k: v for _, s in changes[:1] for k, v in s.attributes.items() if k in ENTITY_ATTRIBUTES
        }
        rows = []
        for at, state in changes:
            own = {k: v for k, v in state.attributes.items() if k not in fixed}
            rows.append([at.isoformat(), state.state, *([own] if own else [])])
        entities[entity_id] = {"attributes": fixed, "changes": rows}
    return {
        "start": recording.start.isoformat(),
        "end": recording.end.isoformat(),
        "entities": entities,
    }


def load_recording(path: str | Path) -> Recording:
    """Load a file written by ``mfdhome dump-history``; ``ValueError`` if it isn't one."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        changes = {}
        for entity_id, entity in data["entities"].items():
            rows = []
            for when, state, *own in entity["changes"]:
                at = datetime.fromisoformat(when)
                attributes = {**entity.get("attributes", {}), **(own[0] if own else {})}
                rows.append((at, EntityState(state, attributes, at)))
            changes[entity_id] = tuple(rows)
        start, end = (datetime.fromisoformat(data[k]) for k in ("start", "end"))
        return Recording(start, end, changes)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"{path}: not a history file (mfdhome dump-history): {exc}") from None
