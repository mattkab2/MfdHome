"""Alert definitions. Runtime state (latching, acknowledgement) lives in ``mfd``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # Annotation-only: conditions imports model.binding, so a runtime import would cycle.
    from mfdhome.conditions.model import AnyOf


class Severity(StrEnum):
    """Alert severity, in increasing order of urgency."""

    ADVISORY = "advisory"
    CAUTION = "caution"
    WARNING = "warning"

    @property
    def rank(self) -> int:
        """0 for advisory up to 2 for warning."""
        return list(Severity).index(self)

    @property
    def above(self) -> Severity:
        """The next severity up (a warning's is itself)."""
        order = list(Severity)
        return order[min(self.rank + 1, len(order) - 1)]

    @property
    def needs_ack(self) -> bool:
        """Cautions and warnings latch until acknowledged and ask for attention;
        advisories clear on their own and never do."""
        return self is not Severity.ADVISORY


def _rank(severity: Severity) -> int:
    return severity.rank


@dataclass(frozen=True)
class System:
    """A house system that alerts are grouped under (one annunciator tile each)."""

    id: str
    label: str


@dataclass(frozen=True)
class Level:
    """One of an alert's levels: it is raised at ``severity`` while ``condition``
    holds (the highest such level wins), reading ``message`` and ``short`` there
    (empty: the alert's)."""

    severity: Severity
    condition: AnyOf
    message: str = ""
    short: str = ""


@dataclass(frozen=True)
class AlertTile:
    """The tile a parameterized alert's instances share: dark, it reads ``label``;
    lit, it becomes one tile per lit instance. ``id`` is the alert's own id."""

    id: str
    label: str


@dataclass(frozen=True)
class AlertDef:
    """An alert: raised while ``condition`` holds.

    ``hold`` is how long the condition must hold before the alert is raised,
    and stop holding before it clears (zero: immediately). ``life_safety``
    alerts (smoke, CO, gas, a triggered alarm) are named first among alerts
    of their severity. ``short`` is its tile's label (empty: the message).
    An instance of a parameterized alert (``LEAK BSM`` of ``LEAK``) is an alert
    of its own, sharing ``tile`` with the alert's other instances. An alert
    with ``levels`` is raised at the highest one whose condition holds; then
    ``severity`` is its lowest and ``condition`` holds when any level's does.
    With ``escalate`` (an advisory or a caution), it shows at least one
    severity above its lowest once active that long. With
    ``clear``, an active alert stays raised until ``clear`` holds. While any link
    it ``requires`` is down, it is frozen as it is.
    """

    id: str
    severity: Severity
    system: str
    message: str
    condition: AnyOf
    hold: timedelta = timedelta(0)
    life_safety: bool = False
    short: str = ""
    tile: AlertTile | None = None
    levels: tuple[Level, ...] = ()
    escalate: timedelta | None = None
    clear: AnyOf | None = None
    requires: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """What its tile reads (lit, for an instance)."""
        return self.short or self.message

    @property
    def reach(self) -> Severity:
        """The highest severity it can show: its highest level, or one step above
        its lowest with ``escalate``."""
        highest = max((lv.severity for lv in self.levels), default=self.severity, key=_rank)
        return max(highest, self.severity.above, key=_rank) if self.escalate else highest

    def _level(self, severity: Severity) -> Level | None:
        return next((lv for lv in self.levels if lv.severity is severity), None)

    def message_at(self, severity: Severity) -> str:
        """The message while showing ``severity`` (its level's, if it has one)."""
        level = self._level(severity)
        return level.message if level and level.message else self.message

    def label_at(self, severity: Severity) -> str:
        """The tile label while showing ``severity`` (its level's, if it has one)."""
        level = self._level(severity)
        return level.short if level and level.short else self.label

    @property
    def shared(self) -> AlertTile:
        """The tile it lights: its own, or the one its alert's instances share."""
        return self.tile or AlertTile(self.id, self.label)


@dataclass(frozen=True)
class LoggedEntity:
    """An entity whose state changes go in the alert log as information rows
    (arming and disarming, say), under ``system`` and named ``label``."""

    entity_id: str
    label: str
    system: str
