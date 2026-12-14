"""The alert information render needs, derived from definitions and the board."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo

from mfdhome.conditions.values import read
from mfdhome.mfd.alerts import INACTIVE, Board, Phase, attention_order, shown
from mfdhome.mfd.history import AlertEvent
from mfdhome.model.alert import AlertDef, LoggedEntity, Severity, System
from mfdhome.model.binding import EntityRef, Status
from mfdhome.model.state import StateSnapshot
from mfdhome.symbols.tile import TileLook

#: How each severity is colored.
SEVERITY_STATUS: Mapping[Severity, Status] = {
    Severity.ADVISORY: Status.ACTIVE,
    Severity.CAUTION: Status.CAUTION,
    Severity.WARNING: Status.WARNING,
}


@dataclass(frozen=True)
class SystemView:
    """What one annunciator tile shows.

    ``severity`` is the worst lit alert (active or latched), ``None`` if dark.
    ``cleared`` means every lit alert at that severity is latched, not active.
    ``unacknowledged`` counts cautions and warnings only: advisories never
    demand attention. ``unavailable`` means every entity the system's alerts
    read has no data, so a dark tile would be misleading.
    """

    severity: Severity | None
    cleared: bool = False
    unacknowledged: bool = False
    unavailable: bool = False


@dataclass(frozen=True)
class TileView:
    """One alert tile as drawn: its label and look, and the alerts it stands for."""

    label: str
    look: TileLook
    alerts: tuple[str, ...]


@dataclass(frozen=True)
class Banner:
    """The annunciator banner: the most urgent alert, plus how many others it stands for.

    A ``quiet`` banner names an acknowledged alert (drawn outlined, without the
    attention cue); otherwise it names one that needs attention.
    """

    alert: AlertDef
    others: int = 0
    quiet: bool = False


@dataclass(frozen=True)
class AlertView:
    """Alert definitions, systems, the shared board and its history, as one render input.

    ``logged`` names the entities whose state changes appear in the log (by
    entity id). ``log_page`` is which page of the alert log to show (0: newest). ``tz`` is
    the zone log times are shown in (``None``: the machine's local time). ``now`` is
    the time the view is of, supplied by the caller: status rules judge age
    conditions (``older_than``) at it (``None``: they don't hold).
    ``severity_dots`` gives tiles their severity dots (the house's ``style``).
    """

    alerts: tuple[AlertDef, ...] = ()
    systems: Mapping[str, System] = field(default_factory=dict)
    board: Board = field(default_factory=dict)
    history: Sequence[AlertEvent] = ()
    logged: Mapping[str, LoggedEntity] = field(default_factory=dict)
    log_page: int = 0
    tz: tzinfo | None = UTC
    now: datetime | None = None
    severity_dots: bool = True

    def phase(self, alert_id: str) -> Phase:
        """Current phase of an alert."""
        return self.board.get(alert_id, INACTIVE).phase

    def severity(self, alert: AlertDef) -> Severity:
        """The severity ``alert`` shows now (see ``mfd.alerts.shown``)."""
        return shown(alert, self.board.get(alert.id, INACTIVE))

    def in_system(self, system: str) -> Iterator[AlertDef]:
        """Alerts grouped under ``system``."""
        return (a for a in self.alerts if a.system == system)

    def system(self, system: str, state: StateSnapshot) -> SystemView:
        """Combine a system's alerts into what its tile shows."""
        members = list(self.in_system(system))
        lit = [a for a in members if self.phase(a.id).lit]
        if lit:
            worst = max((self.severity(a) for a in lit), key=lambda s: s.rank)
            top = [a for a in lit if self.severity(a) is worst]
            cleared = all(self.phase(a.id) is Phase.CLEARED_UNACKED for a in top)
        else:
            worst, cleared = None, False
        unacked = any(self.phase(a.id).unacknowledged and self._needs_ack(a) for a in members)
        return SystemView(worst, cleared, unacked, _no_data(members, state))

    def tiles(self, system: str, state: StateSnapshot) -> list[TileView]:
        """``system``'s alert tiles, in alerts.yaml order. A tile is dark while none
        of its alerts is lit (dotted when none of the entities they read has data);
        otherwise it shows each lit alert (a parameterized alert's lit instances)
        in the severity it shows."""
        shared: dict[str, list[AlertDef]] = {}
        for alert in self.in_system(system):
            shared.setdefault(alert.shared.id, []).append(alert)
        views: list[TileView] = []
        for members in shared.values():
            lit = [a for a in members if self.phase(a.id).lit]
            if lit:
                views.extend(self._lit(a) for a in lit)
            else:
                dots = self.dots(members)
                look = TileLook(None, unavailable=_no_data(members, state), dots=dots)
                views.append(TileView(members[0].shared.label, look, tuple(a.id for a in members)))
        return views

    def dots(self, alerts: Iterable[AlertDef], shown: Severity | None = None) -> frozenset[int]:
        """The dot slots of a tile for ``alerts``: every severity they can show
        (0 advisory to 2 warning), or none without severity dots."""
        if not self.severity_dots:
            return frozenset()
        can = {s.rank for a in alerts for s in a.severities}
        return frozenset(can | {shown.rank} if shown else can)

    def _lit(self, alert: AlertDef) -> TileView:
        phase = self.phase(alert.id)
        severity = self.severity(alert)
        dots = self.dots([alert], severity)
        look = TileLook(
            SEVERITY_STATUS[severity],
            cleared=phase is Phase.CLEARED_UNACKED,
            attention=phase.unacknowledged and self._needs_ack(alert),
            dots=dots,
            filled=severity.rank + 1 if dots else 0,
        )
        return TileView(alert.label_at(severity), look, (alert.id,))

    def active_status(self, systems: tuple[str, ...], alerts: tuple[str, ...]) -> Status | None:
        """Worst *active* caution/warning among the given systems and alert ids."""
        relevant = [
            a
            for a in self.alerts
            if (a.system in systems or a.id in alerts or a.shared.id in alerts)
            and self._needs_ack(a)
            and self.phase(a.id) in (Phase.ACTIVE_UNACKED, Phase.ACTIVE_ACKED)
        ]
        if not relevant:
            return None
        return SEVERITY_STATUS[max((self.severity(a) for a in relevant), key=lambda s: s.rank)]

    def banner(self, shown: Collection[str] = ()) -> Banner | None:
        """The banner to show: the most urgent unacknowledged caution/warning; if there
        is none, quietly, the most urgent active one of a system not ``shown`` on the
        page (in its band or alert panel), so it stays in sight on every page."""
        pending = [a for a in attention_order(self.board, self.alerts) if self._needs_ack(a)]
        if pending:
            return Banner(pending[0], len(pending) - 1)
        elsewhere = [a for a in self.alerts if self._needs_ack(a) and a.system not in shown]
        active = attention_order(self.board, elsewhere, acknowledged=True)
        return Banner(active[0], len(active) - 1, quiet=True) if active else None

    def _needs_ack(self, alert: AlertDef) -> bool:
        return self.severity(alert).needs_ack


def _no_data(alerts: Iterable[AlertDef], state: StateSnapshot) -> bool:
    """Whether every entity these alerts read has no data (``False`` if they read none)."""
    refs = {ref for alert in alerts for ref in _entity_refs(alert)}
    return bool(refs) and all(not read(ref, state).available for ref in refs)


def _entity_refs(alert: AlertDef) -> Iterator[EntityRef]:
    for term in alert.condition.terms:
        for cond in term.conditions:
            if isinstance(cond.ref, EntityRef):
                yield cond.ref


NO_ALERTS = AlertView()
