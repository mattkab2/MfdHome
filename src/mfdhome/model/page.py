"""Page and element definitions, positioned on a logical canvas.

There are eleven element kinds:

- ``SymbolElement``: a registered symbol type (battery, breaker, ...) at a point;
- ``LineElement``: a connection along a polyline, carrying a ``rate`` (a
  two-way line also a ``rate_back``) or reporting a link ``state``;
- ``TextElement``: a static label;
- ``TileElement``: an annunciator tile showing one system's alerts;
- ``NodeElement``: a connection point lines can attach to;
- ``GroupElement``: a container laying out items that connect only through it;
- ``EnclosureElement``: a frame around top-level elements (a cabinet holding
  its relays), sized to them at load time;
- ``LogElement``: the alert log (history), paged by the display's keys;
- ``AlertPanelElement``: every alert as a tile, framed by system;
- ``RoomElement`` and ``WallElement``: floorplan structure (doors, windows
  and sensors on a floorplan are symbols).

Symbols and lines bind HA entities to named *channels* declared by their type.
Status rules, flow and readouts refer to channel names, not entity ids.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from mfdhome.layout.anchors import Anchor
from mfdhome.layout.path import Point
from mfdhome.model.binding import Binding
from mfdhome.model.style import DEFAULT_STYLE, TileStyle

if TYPE_CHECKING:
    # Annotation-only: conditions imports model.binding, so a runtime import would cycle.
    from mfdhome.conditions.model import AnyOf, Rule


class Orientation(StrEnum):
    """Direction of the conductor through a two-terminal symbol."""

    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


@dataclass(frozen=True)
class Name:
    """The element's name label.

    ``anchor=None`` uses the default: top for symbols, beside the line for lines.
    ``along`` (0..1) positions the label along a line and is ignored for symbols.
    """

    text: str
    anchor: Anchor | None = None
    along: float = 0.5
    offset: Point = (0.0, 0.0)


@dataclass(frozen=True)
class Readout:
    """A displayed value from one of the element's channels.

    ``format`` is a named formatter (``auto``, by unit; ``power``,
    ``data_rate``, ``percent``, ``number``, ``raw``) or a Python format string
    applied to the numeric value. ``absolute`` shows the magnitude only
    (useful when direction is shown by a flow arrow). ``anchor=None`` uses the
    default: bottom for symbols, beside the line for lines. ``with_flow`` (on
    a line) shows it only while its direction's flow arrow is drawn: a
    ``rate_back`` readout with the backward arrow, any other with the forward
    one.
    """

    channel: str
    format: str = "auto"
    absolute: bool = False
    anchor: Anchor | None = None
    along: float = 0.5
    offset: Point = (0.0, 0.0)
    with_flow: bool = False


@dataclass(frozen=True)
class StatusSpec:
    """How an element's status is derived; the most severe source wins.

    Sources are ``rules``, plus any *active* alerts listed in ``alerts`` or
    belonging to ``systems``. Latched (cleared but unacknowledged) alerts do not
    affect elements: the element shows the equipment's current state, and the
    latch is shown on the annunciator.
    """

    rules: tuple[Rule, ...] = ()
    systems: tuple[str, ...] = ()
    alerts: tuple[str, ...] = ()


@dataclass(frozen=True)
class FlowSpec:
    """When a line shows flow (the arrow and solid core).

    From a rate: when ``|channel| > threshold``, the sign setting direction.
    The default threshold of 0 shows any nonzero rate; noisy sensors (power
    hovering around zero) should set their own. A two-way line also has a
    ``back`` channel: then each rate is a magnitude in its own direction
    (``channel`` along the points, ``back`` against them), each with its own
    arrow. From a condition: while ``when`` holds (a thermostat's action, a
    valve's state), for lines with no rate to read. ``reverse`` flips the
    direction either way. ``gate`` stops flow from a rate while it fails
    (a feeder with its relay open), whatever the rate reads. ``arrow`` off
    drops the harpoons (the core still shows flow); ``along`` places them at
    that fraction of the line's length (``None``: by the readouts or tag).
    """

    channel: str = "rate"
    threshold: float = 0.0
    when: AnyOf | None = None
    reverse: bool = False
    back: str | None = None
    gate: AnyOf | None = None
    arrow: bool = True
    along: float | None = None


@dataclass(frozen=True)
class SymbolElement:
    """A registered symbol type centered at ``at``."""

    id: str
    type: str
    at: Point
    bind: Mapping[str, Binding] = field(default_factory=dict)
    name: Name | None = None
    status: StatusSpec = StatusSpec()
    readouts: tuple[Readout, ...] = ()
    orientation: Orientation = Orientation.HORIZONTAL
    params: Mapping[str, object] = field(default_factory=dict)
    #: Offsets along their edge, by canonical port name (see ``geometry.port_key``).
    ports: Mapping[str, float] = field(default_factory=dict)


class LineDraw(StrEnum):
    """How a line is drawn. Never a stroke pattern: patterns carry status.

    ``cased`` is a hollow pipe (the default), ``plain`` a single stroke for
    sensing and minor connections, ``wavy`` a single stroke along a sine wave
    for links through the air (radio).
    """

    CASED = "cased"
    PLAIN = "plain"
    WAVY = "wavy"


@dataclass(frozen=True)
class LineTag:
    """A line's service tag (``HW``, ``GAS``, ``SA``), drawn at fraction ``along``."""

    text: str
    along: float = 0.25


@dataclass(frozen=True)
class LineElement:
    """A line along ``points`` (set by routing when the page loads).

    Positive flow runs from the first point toward the last; negative flows
    backward (e.g. grid export). A two-way line's ``rate_back`` flows backward,
    beside its forward ``rate``. ``draw`` picks a hollow pipe (the default),
    a plain line or a wavy (radio) one; see ``LineDraw``. ``tag``
    names what the line carries, the P&ID way, since color can't.
    """

    id: str
    points: tuple[Point, ...] = ()
    bind: Mapping[str, Binding] = field(default_factory=dict)
    name: Name | None = None
    status: StatusSpec = StatusSpec()
    readouts: tuple[Readout, ...] = ()
    flow: FlowSpec | None = None
    draw: LineDraw = LineDraw.CASED
    tag: LineTag | None = None


@dataclass(frozen=True)
class TextElement:
    """A static text label at ``at``; ``align`` is ``start``, ``middle`` or ``end``."""

    id: str
    at: Point
    text: str
    align: str = "middle"


@dataclass(frozen=True)
class TileElement:
    """An annunciator tile for one system, centered at ``at``.

    ``label`` overrides the system's label; ``style`` is the house's system tile.
    """

    id: str
    at: Point
    system: str
    label: str | None = None
    style: TileStyle = DEFAULT_STYLE.system_tile


@dataclass(frozen=True)
class NodeElement:
    """A connection point that isn't equipment (e.g. a bus junction).

    ``junction`` draws a dot; the config loader sets it when three or more
    lines attach to the node. ``lines`` are the ids of the lines attached
    (also set by the loader): the dot shows no data when all of them do.
    """

    id: str
    at: Point
    junction: bool = False
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoomElement:
    """A floorplan room: a polygon with a name, drawn in the structure color.

    Its outline takes a status color only when its ``status`` (rules on
    entities, or alerts) says so, e.g. a room where smoke is detected.
    ``label_at`` places the name (default: the middle of the room).
    """

    id: str
    points: tuple[Point, ...]
    name: str | None = None
    label_at: Point | None = None
    status: StatusSpec = StatusSpec()


@dataclass(frozen=True)
class WallElement:
    """A floorplan wall: a static polyline; ``exterior`` walls are drawn heavier."""

    id: str
    points: tuple[Point, ...]
    exterior: bool = False


@dataclass(frozen=True)
class LogElement:
    """The alert log: history events newest first, in a box at ``at`` (top-left) of ``size``.

    ``systems`` limits it to those systems' alerts (empty: every system, plus
    Home Assistant connection events).
    """

    id: str
    at: Point
    size: tuple[float, float]
    systems: tuple[str, ...] = ()


@dataclass(frozen=True)
class AlertPanelElement:
    """Every alert of ``systems`` as a tile, in columns of framed groups headed by a
    system plate, in a box at ``at`` (top-left) of ``size``. On a display taller
    than the page, the box reaches down to the bottom strip.
    """

    id: str
    at: Point
    size: tuple[float, float]
    systems: tuple[str, ...]


class Frame(StrEnum):
    """How a group's boundary is drawn. Never dashed or dotted: patterns carry status."""

    OUTLINE = "outline"
    NONE = "none"


class Aggregate(StrEnum):
    """How a group derives a channel from its items."""

    SUM = "sum"
    MIN = "min"
    MAX = "max"
    COUNT = "count"  # items whose status equals ``source``


@dataclass(frozen=True)
class DerivedChannel:
    """A group channel computed from its items.

    For ``sum``/``min``/``max``, ``source`` is an item channel name; items
    without usable data are skipped (no data at all gives no data). For
    ``count``, ``source`` is a status name (e.g. ``unavailable``).
    """

    aggregate: Aggregate
    source: str


@dataclass(frozen=True)
class GridLayout:
    """Items in rows of ``columns`` fixed-size cells (the largest item's box)."""

    columns: int
    gap: Point = (16.0, 16.0)
    padding: float = 12.0


@dataclass(frozen=True)
class GroupElement:
    """A container: its ``items`` are laid out inside it and connect only through it.

    ``at`` is the top-left of the group's box and ``size`` its extent; both,
    and the items' positions, are resolved at load time. Item ids are paths
    (``array.p3``). Without status rules, a group takes its items' worst
    caution/warning, and is unavailable only when every item is. ``over_lines``
    draws it above every line, so a line crossing its frame passes under it.
    """

    id: str
    at: Point
    size: Point
    layout: GridLayout
    items: tuple[Element, ...] = ()
    frame: Frame = Frame.OUTLINE
    name: Name | None = None
    channels: Mapping[str, DerivedChannel] = field(default_factory=dict)
    status: StatusSpec = StatusSpec()
    readouts: tuple[Readout, ...] = ()
    over_lines: bool = True
    #: Offsets along their edge, by canonical port name (see ``geometry.port_key``).
    ports: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class EnclosureElement:
    """A frame around elements that share a cabinet (a battery gateway's relays, a
    panel's main breaker). Unlike a group's items, its ``members`` stay ordinary
    top-level elements, placed and connected on their own.

    ``at`` (top-left) and ``size`` are resolved at load time from the members'
    boxes. Its status is the members' worst caution/warning, unavailable only
    when every member is; the frame is drawn like a group's, beneath the lines
    that enter the cabinet unless ``over_lines``.
    """

    id: str
    members: tuple[str, ...]
    at: Point = (0.0, 0.0)
    size: Point = (0.0, 0.0)
    name: Name | None = None
    over_lines: bool = False


type Element = (
    SymbolElement
    | LineElement
    | TextElement
    | TileElement
    | NodeElement
    | GroupElement
    | EnclosureElement
    | LogElement
    | AlertPanelElement
    | RoomElement
    | WallElement
)


@dataclass(frozen=True)
class Page:
    """A page definition on a ``width`` x ``height`` logical canvas.

    ``annunciator`` lists the systems whose alerts fill the band below the page
    on a display taller than it (such as a 4:3 panel), most relevant first.
    """

    id: str
    title: str
    width: float
    height: float
    elements: tuple[Element, ...] = ()
    annunciator: tuple[str, ...] = ()
