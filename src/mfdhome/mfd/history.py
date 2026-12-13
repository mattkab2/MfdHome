"""Alert history: what changed on the board, and when.

Only changes are recorded, never "still active": an alert raised for hours is
one RAISED event and, later, one CLEARED event. Events come from comparing the
board before and after each step or acknowledgement (pure; the caller
supplies the clock), plus Home Assistant connection changes, which explain
gaps in the history.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from mfdhome.mfd.alerts import INACTIVE, Board, Phase, shown
from mfdhome.model.alert import AlertDef, LoggedEntity, Severity
from mfdhome.model.state import StateSnapshot

logger = logging.getLogger(__name__)


class EventKind(StrEnum):
    """What happened."""

    RAISED = "raised"
    ESCALATED = "escalated"  # rose to a higher severity while active
    CLEARED = "cleared"
    ACKED = "acked"
    CONNECTION_LOST = "connection_lost"
    CONNECTION_RESTORED = "connection_restored"
    STATE = "state"  # a logged entity changed state (not an alert)


@dataclass(frozen=True)
class AlertEvent:
    """One history entry. ``alert_id`` is ``None`` for connection and state events;
    ``by`` is the display that acknowledged; ``entity_id`` and ``state`` describe a
    logged entity's change. ``severity`` is the alert's at the time (``None``: its
    definition's, as in history written before severities could change)."""

    at: datetime
    kind: EventKind
    alert_id: str | None = None
    by: str | None = None
    entity_id: str | None = None
    state: str | None = None
    severity: Severity | None = None


#: (before, after) phase -> event. Every phase change maps to exactly one; an
#: unacknowledged alert escalating keeps its phase (see ``board_events``).
_TRANSITIONS = {
    (Phase.INACTIVE, Phase.ACTIVE_UNACKED): EventKind.RAISED,
    (Phase.CLEARED_UNACKED, Phase.ACTIVE_UNACKED): EventKind.RAISED,  # raised again, latched
    (Phase.ACTIVE_UNACKED, Phase.ACTIVE_ACKED): EventKind.ACKED,
    (Phase.ACTIVE_ACKED, Phase.ACTIVE_UNACKED): EventKind.ESCALATED,  # asks for an ACK again
    (Phase.CLEARED_UNACKED, Phase.INACTIVE): EventKind.ACKED,  # a latched alert dismissed
    (Phase.ACTIVE_UNACKED, Phase.CLEARED_UNACKED): EventKind.CLEARED,  # latches
    (Phase.ACTIVE_UNACKED, Phase.INACTIVE): EventKind.CLEARED,  # advisory
    (Phase.ACTIVE_ACKED, Phase.INACTIVE): EventKind.CLEARED,
}


def board_events(
    before: Board,
    after: Board,
    now: datetime,
    known: Mapping[str, AlertDef],
    by: str | None = None,
) -> list[AlertEvent]:
    """The events that turn ``before`` into ``after``, for alerts in ``known`` (by id).

    Alerts no longer defined (dropped from the board when the config changed)
    produce no events. ``by`` is recorded on acknowledgements. Each event
    records the severity shown after it (before it, for one that ends the
    alert) where that differs from the definition's. An acknowledged alert
    following its level down records nothing.
    """
    events = []
    for alert_id in sorted((set(before) | set(after)) & set(known)):
        alert = known[alert_id]
        old_state, new_state = before.get(alert_id, INACTIVE), after.get(alert_id, INACTIVE)
        old, new = old_state.phase, new_state.phase
        if old is new:
            rose = shown(alert, new_state).rank > shown(alert, old_state).rank
            kind = EventKind.ESCALATED if new is Phase.ACTIVE_UNACKED and rose else None
        else:
            kind = _TRANSITIONS.get((old, new))
            if kind is None:
                logger.warning("no history event for %s: %s -> %s", alert_id, old, new)
        if kind is None:
            continue
        severity = shown(alert, new_state if new.lit else old_state)
        acked_by = by if kind is EventKind.ACKED else None
        differs = None if severity is alert.severity else severity
        events.append(AlertEvent(now, kind, alert_id, acked_by, severity=differs))
    return events


#: The Home Assistant event type each alert's change is published as.
HA_EVENT_TYPE = "mfdhome_alert"

_PUBLISHED = frozenset({EventKind.RAISED, EventKind.ESCALATED, EventKind.CLEARED, EventKind.ACKED})


def event_data(event: AlertEvent, known: Mapping[str, AlertDef]) -> dict[str, object] | None:
    """What Home Assistant receives for ``event`` (an ``mfdhome_alert`` event's data),
    or ``None`` for connection and logged-entity events and alerts not in ``known``.

    Carries what a notification needs without the config: the severity shown,
    and the message and tile label at that severity.
    """
    alert = known.get(event.alert_id or "")
    if event.kind not in _PUBLISHED or alert is None:
        return None
    severity = event.severity or alert.severity
    return {
        "kind": event.kind.value,
        "alert": alert.id,
        "system": alert.system,
        "severity": severity.value,
        "message": alert.message_at(severity),
        "short": alert.label_at(severity),
        "life_safety": alert.life_safety,
        "by": event.by,
        "at": event.at.isoformat(),
    }


def state_events(
    previous: Mapping[str, str],
    state: StateSnapshot,
    logged: Iterable[LoggedEntity],
    now: datetime,
) -> tuple[list[AlertEvent], dict[str, str]]:
    """Events for logged entities whose state changed since ``previous``.

    Returns the events and the states to compare against next time. An
    entity seen for the first time sets the baseline without an event, so a
    restart logs nothing; a missing entity counts as ``unavailable``.
    """
    current = {
        e.entity_id: state[e.entity_id].state if e.entity_id in state else "unavailable"
        for e in logged
    }
    events = [
        AlertEvent(now, EventKind.STATE, entity_id=entity_id, state=value)
        for entity_id, value in current.items()
        if entity_id in previous and previous[entity_id] != value
    ]
    return events, current


def prune(events: Iterable[AlertEvent], now: datetime, keep: timedelta) -> list[AlertEvent]:
    """Events no older than ``keep``, in order."""
    cutoff = now - keep
    return [e for e in events if e.at >= cutoff]
