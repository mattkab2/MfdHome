"""Alert latching, house-wide acknowledgement and attention ordering.

Everything here is pure: the caller supplies the clock (``now``) and keeps the
returned board. One board is shared by every display, so one acknowledgement
counts for the whole house.

Phases::

    INACTIVE --raised--> ACTIVE_UNACKED --ack--> ACTIVE_ACKED --cleared--> INACTIVE
                              |  ^
                      cleared |  | raised again
                              v  |
                         CLEARED_UNACKED --ack--> INACTIVE

Cautions and warnings latch through CLEARED_UNACKED; advisories don't latch, so
an unacknowledged advisory that clears goes straight back to INACTIVE.

An alert is raised at a *level* (a severity). While active it can escalate to
a higher one: that asks for acknowledgement again (ACTIVE_ACKED goes back to
ACTIVE_UNACKED). Until acknowledged it shows the highest severity reached;
once acknowledged, it follows its level down.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from mfdhome.conditions.evaluate import EvalContext, holds
from mfdhome.conditions.model import AnyOf
from mfdhome.model.alert import AlertDef, Severity
from mfdhome.model.state import StateSnapshot

logger = logging.getLogger(__name__)


class Phase(StrEnum):
    """Where an alert is in its lifecycle."""

    INACTIVE = "inactive"
    ACTIVE_UNACKED = "active_unacked"
    ACTIVE_ACKED = "active_acked"
    CLEARED_UNACKED = "cleared_unacked"

    @property
    def unacknowledged(self) -> bool:
        """Needs attention."""
        return self in (Phase.ACTIVE_UNACKED, Phase.CLEARED_UNACKED)

    @property
    def lit(self) -> bool:
        """Shown on the annunciator (active, or latched after clearing)."""
        return self is not Phase.INACTIVE


@dataclass(frozen=True)
class AlertState:
    """One alert's runtime state. ``since`` is when it was last raised.

    ``severity`` is the severity it shows, when that differs from its
    definition's (``None``: the definition's; see ``shown``).
    """

    phase: Phase = Phase.INACTIVE
    since: datetime | None = None
    acked_by: str | None = None
    acked_at: datetime | None = None
    severity: Severity | None = None


INACTIVE = AlertState()
_ACTIVE = (Phase.ACTIVE_UNACKED, Phase.ACTIVE_ACKED)

#: alert id -> state. Missing ids are INACTIVE.
type Board = Mapping[str, AlertState]

EMPTY_BOARD: Board = {}

#: alert id -> the level (severity) it is raised at; missing ids aren't raised.
type Levels = Mapping[str, Severity]


def shown(alert: AlertDef, state: AlertState) -> Severity:
    """The severity ``alert`` shows in ``state``."""
    return state.severity or alert.severity


def _stored(alert: AlertDef, level: Severity) -> Severity | None:
    """What ``AlertState.severity`` holds for ``level``: only a difference."""
    return None if level is alert.severity else level


def evaluate_alerts(
    alerts: Iterable[AlertDef],
    state: StateSnapshot,
    board: Board = EMPTY_BOARD,
    now: datetime | None = None,
) -> dict[str, Severity]:
    """The level of every alert whose condition currently holds: its severity, or
    with ``levels`` the highest one holding; at least one severity above its
    lowest once an alert with ``escalate`` has been active that long on
    ``board`` (at ``now``). An alert
    with ``clear`` that is active on ``board`` stays raised until its ``clear``
    condition holds, at its lowest level (an unacknowledged peak still shows:
    see ``step``). Age conditions are judged at ``now``."""
    ctx = EvalContext(state, now=now)
    out = {}
    for alert in alerts:
        if alert.levels:
            held = [lv.severity for lv in alert.levels if holds(lv.condition, ctx)]
            level = max(held, key=lambda s: s.rank) if held else None
        else:
            level = alert.severity if holds(alert.condition, ctx) else None
        current = board.get(alert.id, INACTIVE)
        since, active = current.since, current.phase in _ACTIVE
        if level is None and active and alert.clear and not holds(alert.clear, ctx):
            level = alert.severity
        if level and alert.escalate and now and active and since and now - since >= alert.escalate:
            level = max(level, alert.severity.above, key=lambda s: s.rank)
        if level is not None:
            out[alert.id] = level
    return out


def frozen_alerts(
    alerts: Iterable[AlertDef],
    links: Mapping[str, AnyOf],
    state: StateSnapshot,
    now: datetime | None = None,
) -> frozenset[str]:
    """Ids of alerts that require a link that is down (its condition doesn't hold at
    ``now``)."""
    ctx = EvalContext(state, now=now)
    down = {name for name, condition in links.items() if not holds(condition, ctx)}
    return frozenset(a.id for a in alerts if down.intersection(a.requires))


def _levels(alerts: Iterable[AlertDef], raised: Collection[str] | Levels) -> Levels:
    """``raised`` as levels: ids alone are raised at their alert's severity."""
    if isinstance(raised, Mapping):
        return raised
    return {a.id: a.severity for a in alerts if a.id in raised}


#: alert id -> when its condition started disagreeing with the board (pending a hold).
type Pending = Mapping[str, datetime]


def apply_holds(
    alerts: Iterable[AlertDef],
    raised: Collection[str] | Levels,
    board: Board,
    pending: Pending,
    now: datetime,
) -> tuple[Levels, Pending]:
    """Debounce ``raised`` (levels, or ids raised at their severity) through each
    alert's ``hold``.

    Any change it would make to the board (raise, clear, escalate, or follow
    the level down) only happens once it has wanted to for ``hold``; a blip in
    between resets the wait. Returns the levels to step with and the updated
    pending times.
    """
    levels = _levels(alerts, raised)
    effective = {}
    out = {}
    for alert in alerts:
        current = board.get(alert.id, INACTIVE)
        level = levels.get(alert.id)
        if alert.hold and _step_one(alert, current, level, now) != current:
            start = pending.get(alert.id, now)
            if now - start < alert.hold:
                out[alert.id] = start
                level = shown(alert, current) if current.phase in _ACTIVE else None  # as is
        if level is not None:
            effective[alert.id] = level
    return effective, out


def _step_one(
    alert: AlertDef, current: AlertState, level: Severity | None, now: datetime
) -> AlertState:
    """``current`` after its condition holds at ``level`` (``None``: doesn't hold)."""
    showing = shown(alert, current)
    match current.phase:
        case Phase.INACTIVE if level is not None:
            return AlertState(Phase.ACTIVE_UNACKED, now, severity=_stored(alert, level))
        case Phase.CLEARED_UNACKED if level is not None:  # raised again, keeps its peak
            peak = max(level, showing, key=lambda s: s.rank)
            return AlertState(Phase.ACTIVE_UNACKED, now, severity=_stored(alert, peak))
        case Phase.ACTIVE_UNACKED if level is None:
            return replace(current, phase=Phase.CLEARED_UNACKED) if showing.needs_ack else INACTIVE
        case Phase.ACTIVE_ACKED if level is None:
            return INACTIVE
        case Phase.ACTIVE_UNACKED | Phase.ACTIVE_ACKED if level and level.rank > showing.rank:
            return AlertState(Phase.ACTIVE_UNACKED, current.since, severity=_stored(alert, level))
        case Phase.ACTIVE_ACKED if level and level is not showing:  # follows it down
            return replace(current, severity=_stored(alert, level))
        case _:
            return current


def step(
    board: Board,
    alerts: Iterable[AlertDef],
    raised: Collection[str] | Levels,
    now: datetime,
    frozen: Collection[str] = (),
) -> Board:
    """Advance every alert given those currently raised (levels, or ids raised at
    their severity); ``frozen`` alerts (a link they require is down) stay as they are.

    States for alerts no longer defined are dropped.
    """
    levels = _levels(alerts, raised)
    out = {}
    for alert in alerts:
        current = board.get(alert.id, INACTIVE)
        if alert.id in frozen:
            new = current
        else:
            new = _step_one(alert, current, levels.get(alert.id), now)
        if new.phase is not Phase.INACTIVE:
            out[alert.id] = new
    return out


def acknowledge(board: Board, by: str, now: datetime, ids: Iterable[str] | None = None) -> Board:
    """Acknowledge ``ids`` (all unacknowledged alerts if ``None``) on behalf of ``by``.

    Active alerts become acknowledged; latched (cleared) alerts are dismissed.
    Ids that are not unacknowledged are ignored.
    """
    targets = set(board) if ids is None else set(ids)
    out = dict(board)
    for alert_id in targets:
        current = board.get(alert_id, INACTIVE)
        if current.phase is Phase.ACTIVE_UNACKED:
            out[alert_id] = replace(current, phase=Phase.ACTIVE_ACKED, acked_by=by, acked_at=now)
        elif current.phase is Phase.CLEARED_UNACKED:
            del out[alert_id]
        else:
            logger.debug("ignoring acknowledgement of %s in phase %s", alert_id, current.phase)
    return out


def _priority(alert: AlertDef, state: AlertState) -> tuple[int, int, int, float]:
    """Sort key, smallest first: severity shown, then life safety first, then active
    before cleared, then newest."""
    since = state.since.timestamp() if state.since else 0.0
    cleared = 1 if state.phase is Phase.CLEARED_UNACKED else 0
    return (-shown(alert, state).rank, 0 if alert.life_safety else 1, cleared, -since)


def attention_order(
    board: Board, alerts: Iterable[AlertDef], acknowledged: bool = False
) -> list[AlertDef]:
    """Unacknowledged alerts (with ``acknowledged``: active acknowledged ones instead),
    most urgent first (advisories included, last)."""

    def wanted(alert: AlertDef) -> bool:
        phase = board.get(alert.id, INACTIVE).phase
        return phase is Phase.ACTIVE_ACKED if acknowledged else phase.unacknowledged

    return sorted(filter(wanted, alerts), key=lambda a: _priority(a, board[a.id]))


def most_urgent(board: Board, alerts: Iterable[AlertDef]) -> AlertDef | None:
    """The unacknowledged caution/warning the banner should name, if any.

    Order: warning before caution; life-safety alerts first within a
    severity; active before cleared-but-unacknowledged; most recently raised
    first. Advisories never qualify.
    """
    for alert in attention_order(board, alerts):
        if shown(alert, board[alert.id]).needs_ack:
            return alert
    return None
