"""Pydantic schema for the page, defs, alerts, displays and scenario YAML files.

These models only check the shape of the input. ``build`` turns them into the
frozen model types and does the checks that need context (symbol registry,
defs lookups, bound channels). Nothing outside ``config`` sees these classes.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

from mfdhome.model.binding import CALENDAR_WINDOWS

Level = Literal["normal", "caution", "warning"]
Scalar = str | float
Coord = tuple[float, float]
Fraction = Annotated[float, Field(ge=0.0, le=1.0)]
Ident = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.&-]*$")]
#: A display id, part of its URLs: no '&'.
DisplayId = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]*$")]
EntityId = Annotated[str, Field(pattern=r"^[a-z_]+\.[a-z0-9_]+$")]

PREDICATES = (
    "eq",
    "ne",
    "in",
    "not_in",
    "lt",
    "le",
    "gt",
    "ge",
    "between",
    "unavailable",
    "older_than",
)
#: Field names of the predicates (``in`` is a keyword, so its field is ``in_``).
_PREDICATE_FIELDS = {p + "_" if p == "in" else p for p in PREDICATES}


def _shorthand(key: str) -> BeforeValidator:
    """Accept a bare string as ``{key: string}``."""
    return BeforeValidator(lambda v: {key: v} if isinstance(v, str) else v)


#: ``[x, y]``, or one number for both.
Gap = Annotated[Coord, BeforeValidator(lambda v: [v, v] if isinstance(v, (int, float)) else v)]


class Strict(BaseModel):
    """Base: unknown keys are errors, so typos never pass silently."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


def _window(value: Any) -> Any:
    """A statistics window: a calendar one by name, or a duration (``24h``, ``7d``)."""
    if value in CALENDAR_WINDOWS:
        return value
    seconds = parse_duration(value)
    if seconds is None or seconds <= timedelta(0):
        raise ValueError(f"expected one of {', '.join(CALENDAR_WINDOWS)} or a duration")
    return f"{int(seconds.total_seconds())}s"


#: A statistics window, normalized: ``today``, ``week``, ``month`` or ``"<seconds>s"``.
Window = Annotated[str, BeforeValidator(_window)]
StatKind = Literal["change", "mean", "min", "max"]


def _check_stat(stat: str | None, window: str | None, attribute: str | None) -> None:
    if (stat is None) != (window is None):
        raise ValueError("'stat' and 'window' go together")
    if stat is not None and attribute is not None:
        raise ValueError("'stat' reads the entity's state: no 'attribute'")


class BindModel(Strict):
    """``{entity, attribute, scale, unit}``; a bare string is shorthand for ``{entity: ...}``.

    ``scale`` multiplies numeric values (``-1`` flips a sign convention, ``1000``
    turns kW into W); ``unit`` replaces the entity's unit after scaling. ``stat``
    and ``window`` read a value from Home Assistant's statistics instead.
    """

    entity: EntityId
    attribute: str | None = None
    scale: float = 1.0
    unit: str | None = None
    stat: StatKind | None = None
    window: Window | None = None

    @model_validator(mode="after")
    def _nonzero_scale(self) -> Self:
        if self.scale == 0:
            raise ValueError("'scale' must not be 0")
        _check_stat(self.stat, self.window, self.attribute)
        return self


def _duration(value: Any) -> Any:
    """``90``, ``"90s"``, ``"15m"``, ``"1h"`` or ``"7d"`` -> seconds; other forms pass
    through."""
    if isinstance(value, str) and value[:-1].replace(".", "", 1).isdigit():
        factor = {"s": 1, "m": 60, "h": 3600, "d": 86400}.get(value[-1])
        if factor is not None:
            return float(value[:-1]) * factor
    return value


def parse_duration(value: object) -> timedelta | None:
    """A duration written as in the config (``90``, ``"90s"``, ``"15m"``, ``"1h"``,
    ``"7d"``, or a ``timedelta``); ``None`` if it isn't one or is negative."""
    if isinstance(value, timedelta):
        return value if value >= timedelta(0) else None
    seconds = _duration(value)
    if isinstance(seconds, str) and seconds.replace(".", "", 1).isdigit():
        seconds = float(seconds)  # a bare number of seconds, as text
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds < 0:
        return None
    return timedelta(seconds=seconds)


def _not_negative(value: timedelta) -> timedelta:
    if value < timedelta(0):
        raise ValueError("must not be negative")
    return value


#: A length of time, never negative.
Duration = Annotated[timedelta, BeforeValidator(_duration), AfterValidator(_not_negative)]


class RefOperandModel(Strict):
    """Another value to compare against: a ``channel`` or ``entity`` (with optional
    ``attribute``), times ``scale``, plus ``offset``."""

    channel: str | None = None
    entity: EntityId | None = None
    attribute: str | None = None
    offset: float = 0.0
    scale: float = 1.0

    @model_validator(mode="after")
    def _one_ref(self) -> Self:
        if (self.channel is None) == (self.entity is None):
            raise ValueError("compare against exactly one of 'channel' or 'entity'")
        if self.scale == 0:
            raise ValueError("'scale' must not be 0")
        if self.attribute is not None and self.entity is None:
            raise ValueError("'attribute' is only allowed with 'entity'")
        return self


#: An ordering predicate's operand: a number, or another value (scaled, plus an offset).
Compared = float | RefOperandModel


def _term(value: Any) -> Any:
    """A bare string names a condition from defs; ``use:`` is the old spelling."""
    if isinstance(value, str):
        return {"use": value}
    if isinstance(value, dict) and "use" in value:
        name = value["use"]
        raise ValueError(f"'use: {name}' is now just the name: write {name} in the list")
    return value


#: One item in a condition list: a condition, a condition's name, or an ``all`` group.
Term = Annotated["TermModel", BeforeValidator(_term)]


class TermModel(Strict):
    """One item in a condition list.

    Exactly one of: a condition (``channel`` or ``entity`` plus one predicate),
    a named condition from defs (written as a bare string, held in ``use``), or
    ``all`` (an AND-group, allowed only directly under ``any``).
    """

    channel: str | None = None
    entity: EntityId | None = None
    attribute: str | None = None
    stat: StatKind | None = None
    window: Window | None = None
    use: str | None = None
    all_: list[Term] | None = Field(default=None, alias="all")

    eq: Scalar | None = None
    ne: Scalar | None = None
    in_: list[Scalar] | None = Field(default=None, alias="in")
    not_in: list[Scalar] | None = None
    lt: Compared | None = None
    le: Compared | None = None
    gt: Compared | None = None
    ge: Compared | None = None
    between: Coord | None = None
    unavailable: bool | None = None
    older_than: Duration | None = None

    def predicates(self) -> dict[str, Any]:
        """The predicates set on this term, by YAML name, with their operands."""
        return self.model_dump(by_alias=True, exclude_none=True, include=_PREDICATE_FIELDS)

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        refs = [r for r in ("channel", "entity") if getattr(self, r) is not None]
        preds = self.predicates()
        if self.use is not None:
            return self
        if self.all_ is not None:
            if refs or preds or self.attribute is not None:
                raise ValueError("'all' cannot be combined with other keys")
            return self
        if len(refs) != 1:
            raise ValueError("a condition needs exactly one of 'channel' or 'entity'")
        if (self.attribute is not None or self.stat is not None) and self.entity is None:
            raise ValueError("'attribute' and 'stat' are only allowed with 'entity'")
        _check_stat(self.stat, self.window, self.attribute)
        if len(preds) != 1:
            raise ValueError(f"a condition needs exactly one predicate: {', '.join(PREDICATES)}")
        if self.between is not None and self.between[0] > self.between[1]:
            raise ValueError("'between' must be [low, high]")
        return self


class ExprModel(Strict):
    """A condition expression: ``any`` (OR of items) or ``when`` (AND of items)."""

    any_: list[Term] | None = Field(default=None, alias="any")
    when: list[Term] | None = None

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        if (self.any_ is None) == (self.when is None):
            raise ValueError("give exactly one of 'any' or 'when'")
        return self


def _bind_form(value: Any) -> str:
    return (
        "ExprModel" if isinstance(value, dict) and value.keys() & {"when", "any"} else "BindModel"
    )


#: A channel's binding: an entity (a bare string is shorthand) or a condition
#: (``{when: [...]}`` or ``{any: [...]}``), read as ``on``/``off``. Tagged like
#: ``LevelCondition``, so error locations leave the tags out.
Bind = Annotated[
    Annotated[Annotated[BindModel, _shorthand("entity")], Tag("BindModel")]
    | Annotated[ExprModel, Tag("ExprModel")],
    Discriminator(_bind_form),
]


class HoldModel(Strict):
    """How long a held condition waits to show a change: ``on`` once it starts
    holding, ``off`` once it stops."""

    on: Duration = timedelta(0)
    off: Duration = timedelta(0)


class NamedConditionModel(ExprModel):
    """A named condition in defs; ``for`` holds it (one duration both ways, or
    ``{on, off}``)."""

    hold: Duration | HoldModel | None = Field(default=None, alias="for")


class AnyModel(Strict):
    """An OR of condition items (``{any: [...]}``)."""

    any_: list[Term] = Field(alias="any")


#: A status level's condition: a ``when`` list (AND), or ``{any: [...]}`` (OR). The
#: tags look like pydantic's own union tags, so error locations leave them out.
LevelCondition = Annotated[
    Annotated[list[Term], Tag("list[Term]")] | Annotated[AnyModel, Tag("AnyModel")],
    Discriminator(lambda v: "AnyModel" if isinstance(v, dict) else "list[Term]"),
]


class ThresholdsModel(Strict):
    """Numeric limits; at or beyond a limit takes that level."""

    warning_low: float | None = None
    caution_low: float | None = None
    caution_high: float | None = None
    warning_high: float | None = None


class StateMapModel(Strict):
    """A named state map: levels for listed states, ``default`` for any other."""

    states: dict[str, Level]
    default: Level | None = None


class StatusModel(Strict):
    """Status: ``caution`` and ``warning`` conditions, ``thresholds``/``map``
    shorthands on the ``from`` channel, and alerts."""

    from_: str | None = Field(default=None, alias="from")
    thresholds: str | ThresholdsModel | None = None
    map: str | dict[str, Level] | None = None
    default: Level | None = None
    caution: LevelCondition | None = None
    warning: LevelCondition | None = None
    systems: list[Ident] = []
    alerts: list[Ident] = []

    @model_validator(mode="before")
    @classmethod
    def _rules_are_levels(cls, data: Any) -> Any:
        if isinstance(data, dict) and "rules" in data:
            raise ValueError(
                "'rules' is replaced by 'caution:' and 'warning:', each a 'when' list "
                "or {any: [...]}: '{level: caution, when: [x]}' is 'caution: [x]'"
            )
        return data

    @model_validator(mode="after")
    def _default_needs_map(self) -> Self:
        if self.default is not None and self.map is None:
            raise ValueError("'default' is only allowed with 'map'")
        return self


class NameModel(Strict):
    """Element name label; a bare string is shorthand for ``{text: ...}``."""

    text: str
    anchor: str | None = None
    along: Fraction = 0.5
    offset: Coord = (0.0, 0.0)


Name = Annotated[NameModel | None, _shorthand("text")]


class ReadoutModel(Strict):
    """A displayed channel value; a bare string is shorthand for ``{value: ...}``.

    ``format`` defaults to ``auto`` (by unit); ``abs`` to true on lines (the
    arrow shows direction) and false on symbols.
    """

    value: str
    format: str = "auto"
    abs: bool | None = None
    anchor: str | None = None
    along: Fraction = 0.5
    offset: Coord = (0.0, 0.0)
    with_flow: bool = False  # lines: only while that direction's arrow is drawn


Readouts = list[Annotated[ReadoutModel, _shorthand("value")]]


class TagModel(Strict):
    """A line's service tag; a bare string is shorthand for ``{text: ...}``."""

    text: Annotated[str, Field(min_length=1, max_length=4)]
    along: Annotated[float, Field(ge=0.0, le=1.0)] = 0.25


class ArrowModel(Strict):
    """Where a line's flow arrow goes: ``along`` its length (0 to 1; default: by
    its readouts or tag)."""

    along: Annotated[float, Field(ge=0.0, le=1.0)] | None = None


class FlowModel(Strict):
    """Flow arrow rule; ``flow: true`` is shorthand for the defaults.

    Flow comes from a rate (``from``, ``threshold``) or, with ``when``/``any``
    (the same forms as status rules), from a condition. ``while`` (a
    ``when``-style list) gates flow from a rate: none while it fails, such as
    a feeder with its relay open. On a two-way line (``rate_back`` bound) the
    threshold applies to both directions, and a condition isn't allowed.
    ``reverse`` flips the direction. ``arrow: false`` drops the harpoon (the
    core still shows flow); ``arrow: {along: 0.8}`` places it.
    """

    from_: str = Field(default="rate", alias="from")
    threshold: Annotated[float, Field(ge=0.0)] = 0.0
    any_: list[Term] | None = Field(default=None, alias="any")
    when: list[Term] | None = None
    while_: list[Term] | None = Field(default=None, alias="while")
    reverse: bool = False
    arrow: Annotated[
        ArrowModel | None,
        BeforeValidator(lambda v: {} if v is True else None if v is False else v),
    ] = ArrowModel()

    @model_validator(mode="after")
    def _rate_or_condition(self) -> Self:
        if self.any_ is not None and self.when is not None:
            raise ValueError("give at most one of 'any' or 'when'")
        if (self.any_ is not None or self.when is not None) and (
            {"from_", "threshold"} & self.model_fields_set
        ):
            raise ValueError("flow from a condition has no 'from' or 'threshold'")
        if self.while_ is not None and (self.any_ is not None or self.when is not None):
            raise ValueError(
                "'while' gates flow from a rate; flow from a condition takes only 'when' or 'any'"
            )
        return self


class _Bound(Strict):
    """Fields shared by symbols and lines."""

    id: Ident
    type: str
    bind: dict[str, Bind] = {}
    name: Name = None
    status: StatusModel | None = None
    readouts: Readouts = []


class PortModel(Strict):
    """Where a line attaches: ``offset`` slides the port along its edge."""

    offset: float


class SymbolModel(_Bound):
    """A registered symbol type at a point."""

    at: Coord
    orientation: Literal["horizontal", "vertical"] = "horizontal"
    params: dict[str, Any] = {}
    ports: dict[str, PortModel] = {}


Endpoint = Coord | str


class LineModel(_Bound):
    """A line from ``from`` to ``to``: auto-routed, or through ``via`` bends.

    An endpoint is a coordinate, a node id, or ``element.port``.
    """

    type: Literal["line"]
    from_: Endpoint = Field(alias="from")
    to: Endpoint
    via: list[Coord] = []
    flow: Annotated[
        FlowModel | None,
        BeforeValidator(lambda v: {} if v is True else None if v is False else v),
    ] = None
    draw: Literal["cased", "plain", "wavy"] = "cased"
    tag: Annotated[
        TagModel | None, BeforeValidator(lambda v: {"text": v} if isinstance(v, str) else v)
    ] = None

    @model_validator(mode="before")
    @classmethod
    def _removed_keys(cls, data: Any) -> Any:
        if isinstance(data, dict) and "casing" in data:
            raise ValueError(
                "'casing' is replaced by 'draw': 'casing: false' is 'draw: plain', "
                "'casing: true' is 'draw: cased' (the default)"
            )
        if isinstance(data, dict) and {"route", "elbow"} & data.keys():
            raise ValueError("'route' and 'elbow' are removed: give the bends with 'via'")
        return data


class TextModel(Strict):
    """A static label."""

    id: Ident
    type: Literal["text"]
    at: Coord
    text: str
    align: Literal["start", "middle", "end"] = "middle"


class NodeModel(Strict):
    """A connection point (bus junction)."""

    id: Ident
    type: Literal["node"]
    at: Coord


class TileModel(Strict):
    """An annunciator tile for one system."""

    id: Ident
    type: Literal["tile"]
    at: Coord
    system: Ident
    label: str | None = None


class RoomModel(Strict):
    """A floorplan room: a polygon, a name, and status rules on entities or alerts."""

    id: Ident
    type: Literal["room"]
    points: Annotated[list[Coord], Field(min_length=3)]
    name: str | None = None
    label_at: Coord | None = None
    status: StatusModel | None = None


class WallModel(Strict):
    """A floorplan wall: a polyline, optionally an exterior (heavier) wall."""

    id: Ident
    type: Literal["wall"]
    points: Annotated[list[Coord], Field(min_length=2)]
    exterior: bool = False


class LogModel(Strict):
    """The alert log: a box (top-left ``at``, ``size``), optionally limited to some systems."""

    id: Ident
    type: Literal["alert_log"]
    at: Coord
    size: tuple[Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)]]
    systems: list[Ident] = []


class AlertPanelModel(Strict):
    """Every alert as a tile, framed by system; ``at`` is the box's top-left corner."""

    id: Ident
    type: Literal["alert_panel"]
    at: Coord
    size: tuple[Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)]]
    systems: list[Ident] = []


class GridModel(Strict):
    """A group's grid: ``columns`` per row, ``gap`` between cells."""

    columns: Annotated[int, Field(ge=1)]
    gap: Gap = (16.0, 16.0)


class DerivedModel(Strict):
    """A derived channel: exactly one of ``sum``/``min``/``max`` (an item channel)
    or ``count`` (an item status)."""

    sum: str | None = None
    min: str | None = None
    max: str | None = None
    count: Literal["normal", "caution", "warning", "unavailable"] | None = None

    @model_validator(mode="after")
    def _one(self) -> Self:
        given = [k for k in ("sum", "min", "max", "count") if getattr(self, k) is not None]
        if len(given) != 1:
            raise ValueError("give exactly one of 'sum', 'min', 'max' or 'count'")
        return self


class GroupModel(Strict):
    """A container; ``at`` is its top-left corner. Items are validated one by one,
    laid out by ``grid``, ``padding`` in from the frame."""

    id: Ident
    type: Literal["group"]
    at: Coord
    grid: GridModel
    padding: Annotated[float, Field(ge=0)] = 12.0
    frame: Literal["outline", "none"] = "outline"
    over_lines: bool = True
    ports: dict[str, PortModel] = {}
    name: Name = None
    status: StatusModel | None = None
    readouts: Readouts = []
    channels: dict[Ident, dict[str, Any]] = {}  # validated one by one as DerivedModel
    item_defaults: dict[str, Any] = {}
    items: Annotated[list[dict[str, Any]], Field(min_length=1)]

    @model_validator(mode="before")
    @classmethod
    def _layout_is_grid(cls, data: Any) -> Any:
        if isinstance(data, dict) and "layout" in data:
            raise ValueError(
                "'layout: {grid: {...}}' is now 'grid: {columns, gap}', with 'padding' "
                "beside it on the group"
            )
        return data


class EnclosureModel(Strict):
    """A frame around elements that share a cabinet; they keep their own places and lines."""

    id: Ident
    type: Literal["enclosure"]
    contains: Annotated[list[Ident], Field(min_length=1)]
    padding: Annotated[float, Field(ge=0)] = 12.0
    over_lines: bool = False
    name: Name = None


class StaleGroupModel(Strict):
    """One device's entities, stale together: only once none has reported for ``after``."""

    after: Duration
    entities: list[EntityId] = Field(min_length=1)


#: SVG path data: commands and numbers only.
PathData = Annotated[str, Field(pattern=r"^[MmLlHhVvCcSsQqTtAaZz0-9eE.,\s+-]+$")]
SHAPE_KINDS = ("rect", "circle", "line", "path", "text")


class ShapeModel(Strict):
    """One shape of a glyph, in the glyph's box: exactly one of ``rect`` (x, y, w,
    h), ``circle`` (cx, cy, r), ``line`` (x1, y1, x2, y2), ``path`` (SVG path data)
    or ``text`` (centered on ``at``)."""

    rect: tuple[float, float, float, float] | None = None
    circle: tuple[float, float, float] | None = None
    line: tuple[float, float, float, float] | None = None
    path: PathData | None = None
    text: Annotated[str, Field(min_length=1)] | None = None
    at: Coord | None = None
    radius: Annotated[float, Field(ge=0)] = 0.0
    scale: Annotated[float, Field(gt=0)] | None = None
    outline: bool = False
    fill: Literal["none", "active", "solid"] = "none"
    when: list[Scalar] | None = None

    @property
    def kind(self) -> str:
        """Which shape this is (validated to be exactly one)."""
        return next(k for k in SHAPE_KINDS if getattr(self, k) is not None)

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        given = [k for k in SHAPE_KINDS if getattr(self, k) is not None]
        if len(given) != 1:
            raise ValueError("give exactly one of rect, circle, line, path or text")
        text = given[0] == "text"
        if text != (self.at is not None):
            raise ValueError("a text needs 'at', and only a text takes it")
        if text and (self.outline or self.fill != "none"):
            raise ValueError("a text takes no 'outline' or 'fill'")
        if self.scale is not None and not text:
            raise ValueError("'scale' sizes a text")
        if self.radius and given[0] != "rect":
            raise ValueError("'radius' rounds a rect's corners")
        if given[0] == "line" and self.fill != "none":
            raise ValueError("a line takes no 'fill'")
        return self


class GlyphModel(Strict):
    """A user-defined symbol: its box, active states, extra numeric channels, ports
    on its edges and shapes."""

    size: tuple[Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)]]
    active: list[Scalar] = ["on"]
    channels: list[Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")]] = []
    ports: dict[Ident, Coord] = {}
    shapes: Annotated[list[ShapeModel], Field(min_length=1)]


#: A color as ``#rrggbb``.
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class ThemeColorsModel(Strict):
    """A built-in theme's colors, by role; those left out keep the theme's."""

    normal: Color | None = None
    caution: Color | None = None
    warning: Color | None = None
    active: Color | None = None
    unavailable: Color | None = None
    background: Color | None = None


class TileStyleModel(Strict):
    """One kind of tile: its width, severity dots, and where a cleared tile's CLR goes
    (``column`` down the right side, or the top-right ``corner``)."""

    width: Annotated[float, Field(gt=0)] | None = None
    dots: bool | None = None
    clear: Literal["column", "corner"] | None = None


class SystemTileStyleModel(Strict):
    """System tiles (no severity dots)."""

    width: Annotated[float, Field(gt=0)] | None = None
    clear: Literal["column", "corner"] | None = None


class TilesModel(Strict):
    """Alert tiles in the alert panel and the band, system tiles, the longest label
    line (``chars``) and the gaps between tiles (``[across, down]``)."""

    panel: TileStyleModel = TileStyleModel()
    band: TileStyleModel = TileStyleModel()
    system: SystemTileStyleModel = SystemTileStyleModel()
    chars: Annotated[int, Field(ge=1)] | None = None
    gap: Gap | None = None


class KeysModel(Strict):
    """The soft keys: each key's width (a system plate's too) and the bottom strip's
    height (keys and banner)."""

    width: Annotated[float, Field(ge=80)] | None = None
    height: Annotated[float, Field(ge=24)] | None = None


class StyleModel(Strict):
    """House-wide drawing choices: junction dots (``dot`` or ``none``), tiles, soft
    keys, and the built-in themes' colors."""

    junctions: Literal["dot", "none"] = "dot"
    tiles: TilesModel = TilesModel()
    keys: KeysModel = KeysModel()
    themes: dict[str, ThemeColorsModel] = {}

    @model_validator(mode="before")
    @classmethod
    def _dots_per_tile(cls, data: Any) -> Any:
        if isinstance(data, dict) and "severity_dots" in data:
            raise ValueError(
                "'severity_dots' is replaced by 'dots' per kind of tile: "
                "'severity_dots: false' is 'tiles: {panel: {dots: false}, band: {dots: false}}'"
            )
        return data


class StaleModel(Strict):
    """How long entities may go unreported before their data counts as stale."""

    default: Duration | None = None
    entities: dict[EntityId, Duration] = {}
    groups: dict[Ident, StaleGroupModel] = {}

    @model_validator(mode="after")
    def _one_limit(self) -> Self:
        seen = set(self.entities)
        for group in self.groups.values():
            twice = seen & set(group.entities)
            if twice:
                raise ValueError(f"{sorted(twice)[0]} has more than one limit (entities, groups)")
            seen |= set(group.entities)
        return self


class DefsModel(Strict):
    """Shared definitions: thresholds, state maps, conditions, staleness limits,
    ``average`` overrides (entity -> averaged or live), zero bridging (entity ->
    how long a 0 after a non-zero reading counts as that reading), the house's
    drawing ``style``,
    ``placeholders`` (entities used before Home Assistant has them) and ``glyphs``
    (user-defined symbols)."""

    style: StyleModel | None = None
    stale_after: StaleModel | None = None
    average: dict[EntityId, bool] | None = None
    bridge_zero: dict[EntityId, Duration] | None = None
    placeholders: list[EntityId] | None = None
    glyphs: dict[Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]*$")], GlyphModel] | None = None
    thresholds: dict[Ident, ThresholdsModel] = {}
    maps: dict[Ident, StateMapModel] = {}
    conditions: dict[Ident, NamedConditionModel] = {}

    @model_validator(mode="before")
    @classmethod
    def _averaging(cls, data: Any) -> Any:
        if isinstance(data, dict) and "averaging" in data:
            raise ValueError(
                "'averaging: {entities: {...}}' is now 'average: {...}': average: {sensor.x: false}"
            )
        return data


class LevelModel(ExprModel):
    """One of an alert's levels: a severity while its condition holds."""

    severity: Literal["advisory", "caution", "warning"]
    message: str | None = None
    short: str | None = None


class AlertModel(ExprModel):
    """One alert; its condition uses the same ``any``/``when`` forms as status rules,
    or ``levels`` (each a severity and a condition) instead of both ``severity``
    and a condition. A parameterized alert's ``each`` is expanded before
    validation (one alert per instance), so it never reaches this model."""

    id: Ident
    severity: Literal["advisory", "caution", "warning"] | None = None
    levels: Annotated[list[LevelModel], Field(min_length=1)] | None = None
    system: Ident
    message: str
    short: str | None = None
    hold: Duration | None = Field(default=None, alias="for")
    escalate: Duration | None = None
    clear: list[Term] | None = None  # AND, like 'when'
    requires: list[Ident] = []  # links (see AlertsModel.links)
    life_safety: bool = False

    @model_validator(mode="after")
    def _one_form(self) -> Self:
        if self.escalate is not None and not self.escalate:
            raise ValueError("'escalate' must be longer than 0 (leave it out to never escalate)")
        conditions = (self.any_ is not None) + (self.when is not None)
        if self.levels is not None:
            if self.severity is not None or conditions:
                raise ValueError("'levels' replaces 'severity' and 'any'/'when'")
            severities = [lv.severity for lv in self.levels]
            if len(set(severities)) != len(severities):
                raise ValueError("give each severity at most one level")
            return self
        if self.severity is None:
            raise ValueError("give 'severity' (or 'levels')")
        if conditions != 1:
            raise ValueError("give exactly one of 'any' or 'when'")
        return self


class InstanceModel(Strict):
    """One instance of a parameterized alert (an entry of its ``each``): ``short``
    ends its tile's label, ``name`` its message (default: ``short``). ``entity``
    fills the alert's condition items that name no entity; or the instance has
    its own ``any``/``when`` (kept raw: validated as part of the alert).
    ``severity`` and ``for`` replace the alert's."""

    short: str
    name: str | None = None
    entity: EntityId | None = None
    severity: Literal["advisory", "caution", "warning"] | None = None
    hold: Duration | None = Field(default=None, alias="for")
    any_: list[Any] | None = Field(default=None, alias="any")
    when: list[Any] | None = None

    @model_validator(mode="after")
    def _one_condition(self) -> Self:
        if self.any_ is not None and self.when is not None:
            raise ValueError("give at most one of 'any' or 'when'")
        return self


class LoggedModel(Strict):
    """An entity whose state changes go in the alert log."""

    entity: EntityId
    label: str
    system: Ident


class AlertsModel(Strict):
    """The alerts file. Alerts are validated one by one so all problems surface."""

    systems: list[Ident] = []  # each an annunciator plate, reading its id
    links: dict[Ident, ExprModel] = {}  # what alerts 'require': up while it holds
    alerts: list[dict[str, Any]] = []
    log: list[LoggedModel] = []

    @field_validator("systems", mode="before")
    @classmethod
    def _systems_list(cls, data: Any) -> Any:
        if isinstance(data, dict):
            raise ValueError(
                "'systems' is a list now, and each plate reads its id: "
                "'systems: {SEC: {label: SEC}}' is 'systems: [SEC]'"
            )
        return data


class DisplayModel(Strict):
    """One display: theme, pixel size, home page, selectable pages, and for a device
    that shows images its panel and refresh; ``average`` sets an averaging window."""

    theme: str
    size: tuple[Annotated[int, Field(gt=0)], Annotated[int, Field(gt=0)]]
    home: Ident | None = None  # default: the first of pages
    pages: list[Ident] = []
    alerts_page: Ident | None = None  # default: home
    panel: str | None = None  # panel profile: served as PNG or QOI snapshots
    refresh: Duration | None = None  # how often a panel redraws measurements
    average: Duration | None = None  # averaging window (e-paper: refresh; 0: live)
    attention: Literal["flash", "pulse"] | None = None  # browser displays; default: the theme's


class DisplaysModel(Strict):
    """The displays file."""

    displays: dict[DisplayId, DisplayModel] = {}


class CanvasModel(Strict):
    """Logical canvas size."""

    width: Annotated[float, Field(gt=0)]
    height: Annotated[float, Field(gt=0)]


class PageModel(Strict):
    """A page file (its id is the file name). Elements are validated one by one
    against their type's model; the page draws its ``title``."""

    title: str
    canvas: CanvasModel = CanvasModel(width=1000, height=600)
    annunciator: list[Ident] = []  # systems in the band on taller displays
    defs: DefsModel | None = None
    elements: list[dict[str, Any]] = []

    @model_validator(mode="before")
    @classmethod
    def _id_is_file_name(cls, data: Any) -> Any:
        if isinstance(data, dict) and "page" in data:
            raise ValueError("the page id is the file name: drop 'page:'")
        return data


class ScenarioStateModel(Strict):
    """One entity's state in a scenario step: a state string (keeping the entity's
    attributes), or with attributes that replace them."""

    state: str
    attributes: dict[str, Any] | None = None


class ScenarioStepModel(Strict):
    """A scenario step: at ``at``, set and remove entities and maybe (dis)connect."""

    at: Duration
    set: dict[
        EntityId,
        Annotated[
            ScenarioStateModel,
            BeforeValidator(lambda v: {"state": str(v)} if not isinstance(v, dict) else v),
        ],
    ] = {}
    remove: list[EntityId] = []
    connected: bool | None = None
    ack: Literal["banner", "all"] | list[str] | None = None  # after the step's changes
    by: str = "scenario"  # who acknowledges
    caption: str | None = None  # shown from this step on (demo); "" clears it
    advance: Duration = timedelta(0)  # move the clock on: holds and escalation play out


class ActionModel(Strict):
    """A button on the demo page: steps timed from the press."""

    label: str | None = None  # default: the action's name
    steps: list[ScenarioStepModel]


class ExpectModel(Strict):
    """What should hold at ``at`` (``mfdhome simulate``): ``lit`` exactly these alerts
    lit, ``includes`` at least these, ``banner`` the alert the banner names (``null``:
    none)."""

    at: Duration
    lit: list[str] | None = None
    includes: list[str] = []
    banner: str | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.lit is None and not self.includes and "banner" not in self.model_fields_set:
            raise ValueError("give 'lit', 'includes' or 'banner'")
        return self


class ScenarioModel(Strict):
    """A scenario file: an optional starting states file, steps, a loop period and
    expectations."""

    states: str | None = None  # a states JSON file, relative to the scenario file
    loop: Duration | None = None
    steps: list[ScenarioStepModel] = []
    expect: list[ExpectModel] = []
    actions: dict[Ident, ActionModel] = {}

    @model_validator(mode="after")
    def _no_looping_actions(self) -> Self:
        if self.actions and self.loop is not None:
            raise ValueError("a scenario with 'actions' doesn't 'loop'")
        return self
