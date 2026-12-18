"""Shared visual status vocabulary and entity references."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mfdhome.conditions.model import AnyOf


class Status(StrEnum):
    """Shared visual language across all targets."""

    NORMAL = "normal"  # green
    CAUTION = "caution"  # amber
    WARNING = "warning"  # red
    ACTIVE = "active"  # cyan: flow / active
    UNAVAILABLE = "unavailable"  # gray, dotted


#: Statistics Home Assistant computes, and calendar windows (in HA's time zone).
STAT_KINDS = ("change", "mean", "min", "max")
CALENDAR_WINDOWS = ("today", "week", "month")


@dataclass(frozen=True)
class Statistic:
    """A value from Home Assistant's statistics: ``kind`` (``change``: a total's use;
    ``mean``, ``min``, ``max``) over ``window`` (a calendar window, or a rolling one
    written in seconds, ``"86400s"``)."""

    kind: str
    window: str

    def key(self, entity_id: str) -> str:
        """Where the value sits in a snapshot: ``sensor.gas#change/today``."""
        return f"{entity_id}#{self.kind}/{self.window}"


@dataclass(frozen=True)
class EntityRef:
    """A reference to an entity's state, or to one of its attributes.

    ``scale`` multiplies numeric values when read (e.g. ``-1`` for an inverter
    that reports export as positive, ``1000`` for kW to W); ``unit`` replaces
    the entity's own unit of measurement (give it when scaling changes units).
    ``stat`` reads a value from the entity's statistics instead of its state.
    """

    entity_id: str
    attribute: str | None = None
    scale: float = 1.0
    unit: str | None = None
    stat: Statistic | None = None

    @property
    def key(self) -> str:
        """The snapshot entry this reads: the entity's, or its statistic's."""
        return self.entity_id if self.stat is None else self.stat.key(self.entity_id)


@dataclass(frozen=True)
class ElementRef:
    """A reference to another element's channel (e.g. a group's derived ``power``)."""

    element_id: str
    channel: str


@dataclass(frozen=True)
class ConditionBinding:
    """A channel bound to a condition (``{when: [...]}``): ``on`` while ``expr`` holds,
    ``off`` otherwise, no data when every value it reads is missing. Entities only."""

    expr: AnyOf


#: What a channel can be bound to.
type Binding = EntityRef | ElementRef | ConditionBinding
