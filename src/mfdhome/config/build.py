"""Turn validated schema models into frozen model objects, with context checks."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from itertools import combinations
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ValidationError

from mfdhome.conditions.hold import Held
from mfdhome.conditions.model import (
    TRUE,
    AnyOf,
    ChannelRef,
    Condition,
    HeldRef,
    Op,
    RefOperand,
    Rule,
    ValueRef,
)
from mfdhome.conditions.sugar import StateMap, Thresholds
from mfdhome.config.errors import Issues, Loc, clean_loc
from mfdhome.config.messages import join, translate, unknown
from mfdhome.config.schema import (
    AlertModel,
    AlertPanelModel,
    AlertsModel,
    AnyModel,
    DefsModel,
    DerivedModel,
    DisplayModel,
    DisplaysModel,
    EnclosureModel,
    ExprModel,
    GlyphModel,
    GroupModel,
    InstanceModel,
    LineModel,
    LogModel,
    NamedConditionModel,
    NameModel,
    NodeModel,
    PageModel,
    PortModel,
    ReadoutModel,
    RoomModel,
    ShapeModel,
    StaleModel,
    StatusModel,
    StyleModel,
    SymbolModel,
    TermModel,
    TextModel,
    ThemeColorsModel,
    ThresholdsModel,
    TileModel,
    WallModel,
)
from mfdhome.layout.anchors import OLD_NAMES, Anchor, anchor_names, parse_anchor
from mfdhome.layout.grid import grid_centers
from mfdhome.layout.path import Point
from mfdhome.layout.route import Port, route
from mfdhome.mfd.display import Display
from mfdhome.model.alert import AlertDef, AlertTile, Level, LoggedEntity, Severity, System
from mfdhome.model.binding import (
    Binding,
    ConditionBinding,
    ElementRef,
    EntityRef,
    Statistic,
    Status,
)
from mfdhome.model.page import (
    Aggregate,
    AlertPanelElement,
    DerivedChannel,
    Element,
    EnclosureElement,
    FlowSpec,
    Frame,
    GridLayout,
    GroupElement,
    LineDraw,
    LineElement,
    LineTag,
    LogElement,
    Name,
    NodeElement,
    Orientation,
    Page,
    Readout,
    RoomElement,
    StatusSpec,
    SymbolElement,
    TextElement,
    TileElement,
    WallElement,
)
from mfdhome.model.state import AveragingPolicy, StalePolicy
from mfdhome.model.style import DEFAULT_STYLE, ClearedMark, Style, TileStyle
from mfdhome.render.annunciator import PLATE_GAP as BAND_PLATE_GAP
from mfdhome.render.panels import MONO, PANELS
from mfdhome.symbols.format import FORMATS, is_valid_format
from mfdhome.symbols.geometry import element_box, find_port, port_key
from mfdhome.symbols.glyph import Fill, Glyph, Shape, edge_direction
from mfdhome.symbols.registry import (
    LINE_BACK,
    LINE_CHANNELS,
    REGISTRY,
    glyph_spec,
    line_primary,
)
from mfdhome.symbols.style import CHAR_WIDTH
from mfdhome.symbols.tile import RING_OUTSET, TILE_COLUMN, tile_lines
from mfdhome.themes.builtin import THEMES
from mfdhome.themes.theme import AttentionKind, Theme


@dataclass(frozen=True)
class Defs:
    """Resolved shared definitions."""

    thresholds: Mapping[str, Thresholds] = field(default_factory=dict)
    conditions: Mapping[str, AnyOf] = field(default_factory=dict)
    stale_after: StalePolicy = field(default_factory=StalePolicy)
    maps: Mapping[str, StateMap] = field(default_factory=dict)
    averaging: AveragingPolicy = field(default_factory=AveragingPolicy)
    bridge_zero: Mapping[str, timedelta] = field(default_factory=dict)
    style: Style = field(default_factory=Style)
    placeholders: frozenset[str] = frozenset()  # used before Home Assistant has them
    glyphs: Mapping[str, Glyph] = field(default_factory=dict)
    held: Mapping[str, Held] = field(default_factory=dict)  # conditions with 'for'

    def merge(self, other: Defs) -> tuple[Defs, list[str]]:
        """Combine two sets of defs; returns the result and any duplicated names."""
        kinds = ("thresholds", "conditions", "maps")
        dupes = sorted(
            f"{kind}.{name}"
            for kind in kinds
            for name in getattr(self, kind).keys() & getattr(other, kind).keys()
        )
        merged = Defs(
            thresholds={**self.thresholds, **other.thresholds},
            conditions={**self.conditions, **other.conditions},
            stale_after=self.stale_after,
            maps={**self.maps, **other.maps},
            averaging=self.averaging,
            bridge_zero=self.bridge_zero,
            style=self.style,
            placeholders=self.placeholders,
            glyphs=self.glyphs,
            held=self.held,
        )
        return merged, dupes


def _statistic(kind: str | None, window: str | None) -> Statistic | None:
    return None if kind is None or window is None else Statistic(kind, window)


def validate[M: BaseModel](model: type[M], data: Any, loc: Loc, issues: Issues) -> M | None:
    """Validate ``data`` against ``model``, recording errors under ``loc``."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        found: dict[Loc, list[str]] = {}
        for err in exc.errors():
            where = clean_loc(loc + tuple(err["loc"]))
            found.setdefault(where, []).append(translate(err, model))
        for where, messages in found.items():
            issues.add(where, join(messages))
        return None


def _state_map(states: Mapping[str, str], default: str | None) -> StateMap:
    mapping = {k.strip().lower(): Status(v) for k, v in states.items()}
    return StateMap(mapping, Status(default or "normal"))


def _thresholds(model: ThresholdsModel) -> Thresholds:
    return Thresholds(model.warning_low, model.caution_low, model.caution_high, model.warning_high)


def _channels(expr: AnyOf) -> Iterator[str]:
    for term in expr.terms:
        for cond in term.conditions:
            for ref in cond.refs():
                if isinstance(ref, ChannelRef):
                    yield ref.channel


# --- conditions -------------------------------------------------------------------------------


type Bound = Mapping[str, object] | None

#: ``bound`` values for contexts that have no channels at all: alerts, and a
#: binding from a condition. Told apart by identity, for their messages.
NO_CHANNELS: Mapping[str, object] = MappingProxyType({})
IN_BINDING: Mapping[str, object] = MappingProxyType({})


def _entity_only(bound: Bound) -> tuple[str, str] | None:
    """For a context without channels: what a channel reference there is told
    ("... use 'entity'") and why a named condition using one is refused."""
    if bound is NO_CHANNELS:
        return "alerts have no channels", "alerts can only use 'entity'"
    if bound is IN_BINDING:
        return (
            "a binding's condition has no channels",
            "a binding's condition can only use 'entity'",
        )
    return None


class _Exprs:
    """Builds DNF expressions, resolving ``use`` against named conditions.

    ``bound`` is the evaluating element's channels; when given, channel
    references are checked against it where they are written (or at the
    ``use`` site for named conditions). Named conditions themselves are built
    with ``bound=None``, since they may be used by several elements.
    ``NO_CHANNELS`` marks contexts without channels (alerts).
    """

    def __init__(
        self,
        named: Mapping[str, NamedConditionModel],
        resolved: Mapping[str, AnyOf],
        issues: Issues,
        prefix: Loc = (),
    ) -> None:
        self.named = named
        self.resolved = dict(resolved)
        self.issues = issues
        self.prefix = prefix
        self.resolving: list[str] = []
        self.held: dict[str, Held] = {}  # named conditions with 'for'

    def use(self, name: str, loc: Loc, bound: Bound = None) -> AnyOf:
        expr = self._resolve(name, loc)
        if bound is None:
            return expr
        entity_only = _entity_only(bound)
        why = f"; {entity_only[1]}" if entity_only else ", which is not bound"
        for channel in sorted(set(_channels(expr)) - bound.keys()):
            self.issues.add(loc, f"condition {name!r} uses channel {channel!r}{why}")
        return expr

    def _resolve(self, name: str, loc: Loc) -> AnyOf:
        if name in self.resolved:
            return self.resolved[name]
        if name not in self.named:
            self.issues.add(loc, unknown("condition", name, self.named))
            return AnyOf()
        if name in self.resolving:
            chain = " -> ".join([*self.resolving[self.resolving.index(name) :], name])
            self.issues.add(loc, f"condition cycle: {chain}")
            return AnyOf()
        self.resolving.append(name)
        model, where = self.named[name], (*self.prefix, "conditions", name)
        expr = self.expr(model, where)
        self.resolving.pop()
        if model.hold is not None:
            if any(_channels(expr)):
                self.issues.add(where, "a held condition is judged house-wide: use 'entity'")
            hold = model.hold
            on, off = (hold, hold) if isinstance(hold, timedelta) else (hold.on, hold.off)
            self.held[name] = Held(expr, on, off)
            expr = AnyOf.single(Condition(HeldRef(name), Op.EQ, "on"))
        self.resolved[name] = expr
        return expr

    def value_ref(
        self,
        channel: str | None,
        entity: str | None,
        attribute: str | None,
        loc: Loc,
        bound: Bound,
        stat: Statistic | None = None,
    ) -> ValueRef:
        """A channel or entity reference, checking the channel is bound where it's used."""
        if channel is None:
            return EntityRef(str(entity), attribute, stat=stat)
        if (entity_only := _entity_only(bound)) is not None:
            self.issues.add((*loc, "channel"), f"{entity_only[0]}; use 'entity'")
        elif bound is not None and channel not in bound:
            self.issues.add((*loc, "channel"), f"channel {channel!r} is not bound")
        return ChannelRef(channel)

    def condition(self, term: TermModel, loc: Loc, bound: Bound) -> AnyOf:
        stat = _statistic(term.stat, term.window)
        ref = self.value_ref(term.channel, term.entity, term.attribute, loc, bound, stat)
        [(op, operand)] = term.predicates().items()
        if isinstance(operand, list):
            operand = tuple(operand)
        elif isinstance(operand, dict):  # compare against another value
            other = self.value_ref(
                operand.get("channel"),
                operand.get("entity"),
                operand.get("attribute"),
                (*loc, op),
                bound,
            )
            operand = RefOperand(other, operand.get("offset", 0.0), operand.get("scale", 1.0))
        return AnyOf.single(Condition(ref, Op(op), operand))

    def _term(self, term: TermModel, loc: Loc, bound: Bound) -> AnyOf:
        """One item of a ``when``/``all`` list: a condition or a condition's name."""
        if term.use is not None:
            return self.use(term.use, loc, bound)
        return self.condition(term, loc, bound)

    def conjunction(self, terms: list[TermModel], loc: Loc, bound: Bound = None) -> AnyOf:
        result = TRUE
        for i, term in enumerate(terms):
            if term.all_ is not None:
                self.issues.add(
                    (*loc, i, "all"), "'all' groups are only allowed directly under 'any'"
                )
            else:
                result = result.and_(self._term(term, (*loc, i), bound))
        return result

    def expr(self, model: ExprModel, loc: Loc, bound: Bound = None) -> AnyOf:
        if model.when is not None:
            return self.conjunction(model.when, (*loc, "when"), bound)
        return self.disjunction(model.any_ or [], (*loc, "any"), bound)

    def disjunction(self, terms: list[TermModel], loc: Loc, bound: Bound = None) -> AnyOf:
        """An ``any`` list: its items ORed, ``all`` groups among them."""
        result = AnyOf()
        for i, term in enumerate(terms):
            item = (*loc, i)
            if term.all_ is not None:
                result = result.or_(self.conjunction(term.all_, (*item, "all"), bound))
            else:
                result = result.or_(self._term(term, item, bound))
        return result


#: Text in tiles and keys is this wide a character, at the widest theme font.
_CHAR = CHAR_WIDTH * max(t.font_size for t in THEMES.values())
#: Room beside a tile's label when it has no side columns.
_TILE_PAD = 4.0
#: The color roles a house may set per theme.
_ROLES = {
    "normal": Status.NORMAL,
    "caution": Status.CAUTION,
    "warning": Status.WARNING,
    "active": Status.ACTIVE,
    "unavailable": Status.UNAVAILABLE,
}


def _tile_style(
    base: TileStyle, width: float | None, dots: bool | None, clear: str | None, chars: int | None
) -> TileStyle:
    return TileStyle(
        base.width if width is None else width,
        base.dots if dots is None else dots,
        base.cleared if clear is None else ClearedMark(clear),
        base.chars if chars is None else chars,
    )


def _tile_room(style: TileStyle) -> float:
    """The width a tile in ``style`` needs: its longest label line, centered between
    its side columns (severity dots on the left, a CLR column on the right)."""
    left = TILE_COLUMN if style.dots else _TILE_PAD
    right = TILE_COLUMN if style.cleared is ClearedMark.COLUMN else _TILE_PAD
    return style.chars * _CHAR + 2 * max(left, right)


def _theme(name: str, base: Theme, model: ThemeColorsModel, issues: Issues, loc: Loc) -> Theme:
    """``base`` in the house's colors. Roles that differ in the built-in theme stay
    apart, so status never reads as another status."""
    given = model.model_dump(exclude_none=True)
    colors = {**base.colors, **{_ROLES[k]: v.lower() for k, v in given.items() if k in _ROLES}}
    background = given.get("background", base.background).lower()
    if name == "mirror" and background != base.background:
        issues.add(
            (*loc, "background"), "the mirror's background stays black: any other lights the glass"
        )
    roles = {**{r: base.colors[s] for r, s in _ROLES.items()}, "background": base.background}
    new = {**{r: colors[s] for r, s in _ROLES.items()}, "background": background}
    for a, b in combinations(roles, 2):
        if roles[a] != roles[b] and new[a] == new[b]:
            issues.add(loc, f"{a} and {b} are both {new[a]}: give them different colors")
    return replace(base, colors=colors, background=background)


def _style(model: StyleModel, issues: Issues, loc: Loc) -> Style:
    """The house's style, checked so tiles hold their labels, rings stay apart and
    plates fit beside and above their tiles."""
    base, tiles, keys = DEFAULT_STYLE, model.tiles, model.keys
    chars = tiles.chars
    panel = _tile_style(
        base.panel_tile, tiles.panel.width, tiles.panel.dots, tiles.panel.clear, chars
    )
    band = _tile_style(base.band_tile, tiles.band.width, tiles.band.dots, tiles.band.clear, chars)
    system = _tile_style(base.system_tile, tiles.system.width, None, tiles.system.clear, chars)
    across, down = tiles.gap or (base.gap_across, base.gap_down)
    themes = dict(base.themes)
    for name, colors in model.themes.items():
        if name not in themes:
            issues.add((*loc, "themes", name), unknown("theme", name, themes))
            continue
        themes[name] = _theme(name, themes[name], colors, issues, (*loc, "themes", name))
    style = Style(
        model.junctions == "dot",
        panel,
        band,
        system,
        across,
        down,
        base.key_width if keys.width is None else keys.width,
        base.key_height if keys.height is None else keys.height,
        themes,
    )
    for kind, tile_style in (("panel", panel), ("band", band), ("system", system)):
        need = _tile_room(tile_style)
        if tile_style.width < need:
            issues.add(
                (*loc, "tiles", kind, "width"),
                f"{kind} tiles must be at least {need:g} wide for "
                f"{tile_style.chars}-character labels",
            )
    if min(across, down) < 2 * RING_OUTSET:
        issues.add(
            (*loc, "tiles", "gap"),
            f"tiles at least {2 * RING_OUTSET:g} apart, or their e-paper rings touch",
        )
    beside = band.width + 2 * across - BAND_PLATE_GAP - RING_OUTSET
    if style.key_width > min(beside, style.panel_slot):
        issues.add(
            (*loc, "keys", "width"),
            f"a system plate is a key wide: at most {min(beside, style.panel_slot):g} with "
            "these tiles (beside the band's first tile, within an alert panel's column)",
        )
    return style


def build_defs(
    model: DefsModel, issues: Issues, base: Defs | None = None, prefix: Loc = ("defs",)
) -> Defs:
    """Resolve a defs model; named conditions may ``use`` each other and ``base`` conditions.

    ``prefix`` is where the defs sit in their file: under ``defs`` in a page,
    at the top level of a shared defs file.
    """
    base = base or Defs()
    exprs = _Exprs(model.conditions, base.conditions, issues, prefix)
    conditions = {name: exprs.use(name, (*prefix, "conditions", name)) for name in model.conditions}
    thresholds = {name: _thresholds(t) for name, t in model.thresholds.items()}
    maps = {name: _state_map(m.states, m.default) for name, m in model.maps.items()}
    stale = model.stale_after or StaleModel()
    groups = stale.groups.values()
    limits = {**stale.entities, **{e: g.after for g in groups for e in g.entities}}
    policy = StalePolicy(stale.default, limits, tuple(frozenset(g.entities) for g in groups))
    averaging = AveragingPolicy(model.average or {})
    style = model.style or StyleModel()
    return Defs(
        thresholds,
        conditions,
        policy,
        maps,
        averaging,
        model.bridge_zero or {},
        _style(style, issues, (*prefix, "style")),
        frozenset(model.placeholders or ()),
        _glyphs(model.glyphs or {}, issues, (*prefix, "glyphs")),
        {**base.held, **exprs.held},
    )


#: Element types that aren't symbols, so a glyph can't take their names.
BUILTIN_TYPES = (
    *("line", "text", "tile", "node", "group", "enclosure"),
    *("alert_log", "alert_panel", "room", "wall"),
)


def _glyphs(models: Mapping[str, GlyphModel], issues: Issues, loc: Loc) -> dict[str, Glyph]:
    """Resolve the house's glyphs, checking names, channels, shapes and ports."""
    out = {}
    for name, model in models.items():
        where = (*loc, name)
        if name in REGISTRY or name in BUILTIN_TYPES:
            issues.add(where, f"{name!r} is a built-in type: give the glyph another name")
            continue
        for i, channel in enumerate(model.channels):
            if channel == "state" or channel in model.channels[:i]:
                issues.add((*where, "channels", i), f"channel {channel!r} is already defined")
        w, h = model.size
        shapes = []
        for i, sm in enumerate(model.shapes):
            shape = _shape(sm)
            left, top, right, bottom = _extent(shape)
            if shape.kind != "path" and (left < 0 or top < 0 or right > w or bottom > h):
                issues.add(
                    (*where, "shapes", i),
                    f"{shape.kind} reaches outside the glyph's box (0, 0 to {w:g}, {h:g})",
                )
            shapes.append(shape)
        for port, point in model.ports.items():
            if edge_direction(point, model.size) is None:
                issues.add(
                    (*where, "ports", port),
                    f"port {port!r} at {list(point)} must lie on an edge of the glyph's box "
                    f"(0, 0 to {w:g}, {h:g}), not a corner",
                )
        out[name] = Glyph(
            name,
            model.size,
            tuple(shapes),
            _states(model.active),
            tuple(dict.fromkeys(c for c in model.channels if c != "state")),
            tuple(model.ports.items()),
        )
    return out


def _states(states: Sequence[object]) -> frozenset[str]:
    return frozenset(str(s).strip().lower() for s in states)


def _shape(model: ShapeModel) -> Shape:
    kind = model.kind
    numbers = {"rect": model.rect, "circle": model.circle, "line": model.line}.get(kind)
    return Shape(
        kind,
        tuple(numbers or model.at or ()),
        d=model.path or "",
        text=model.text or "",
        radius=model.radius,
        scale=model.scale if model.scale is not None else Shape.scale,
        outline=model.outline,
        fill=Fill(model.fill),
        when=None if model.when is None else _states(model.when),
    )


def _extent(shape: Shape) -> tuple[float, float, float, float]:
    """Left, top, right and bottom of a shape's geometry (a text's point)."""
    match shape.kind:
        case "rect":
            x, y, w, h = shape.at
            return min(x, x + w), min(y, y + h), max(x, x + w), max(y, y + h)
        case "circle":
            cx, cy, r = shape.at
            return cx - r, cy - r, cx + r, cy + r
        case "line":
            x1, y1, x2, y2 = shape.at
            return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
        case "text":
            x, y = shape.at
            return x, y, x, y
        case _:
            return 0.0, 0.0, 0.0, 0.0


# --- elements ---------------------------------------------------------------------------------


def _check_system(system: str, systems: Collection[str], loc: Loc, issues: Issues) -> None:
    """``system`` must be one of ``systems`` (from alerts.yaml)."""
    if system not in systems:
        otherwise = "" if systems else "none defined in alerts.yaml"
        issues.add(loc, unknown("system", system, systems, otherwise=otherwise))


def _anchor(name: str | None, loc: Loc, issues: Issues) -> Anchor | None:
    if name is None:
        return None
    try:
        return parse_anchor(name)
    except ValueError as exc:
        old = name.strip().lower() in OLD_NAMES
        issues.add(loc, str(exc) if old else unknown("anchor", name, anchor_names()))
        return None


type Endpoint = tuple[float, float] | str


@dataclass(frozen=True)
class _PendingLine:
    """A line whose ``from``/``to`` endpoints are resolved after every element is built."""

    id: str
    start: Endpoint
    via: tuple[Point, ...]
    end: Endpoint
    loc: Loc


class _ElementBuilder:
    def __init__(self, defs: Defs, alerts: Alerts, issues: Issues) -> None:
        self.pending: list[_PendingLine] = []
        self.paddings: dict[str, float] = {}  # enclosure id -> padding, until members resolve
        self.defs = defs
        self.alerts = alerts
        self.alert_ids = {a.id for a in alerts.alerts} | {a.shared.id for a in alerts.alerts}
        self.issues = issues
        self.exprs = _Exprs({}, defs.conditions, issues)

    def system(self, system: str, loc: Loc) -> None:
        _check_system(system, self.alerts.systems, loc, self.issues)

    def bind(
        self,
        model: SymbolModel | LineModel,
        allowed: tuple[str, ...],
        required: frozenset[str],
        loc: Loc,
    ) -> dict[str, EntityRef | ConditionBinding]:
        for channel in model.bind:
            if channel not in allowed:
                self.issues.add(
                    (*loc, "bind", channel),
                    unknown(f"{model.type} channel", channel, allowed),
                )
        for channel in sorted(required - model.bind.keys()):
            self.issues.add((*loc, "bind"), f"required channel {channel!r} is not bound")
        out: dict[str, EntityRef | ConditionBinding] = {}
        for k, v in model.bind.items():
            if k not in allowed:
                continue
            if isinstance(v, ExprModel):
                out[k] = ConditionBinding(self.exprs.expr(v, (*loc, "bind", k), IN_BINDING))
            else:
                out[k] = EntityRef(
                    v.entity, v.attribute, v.scale, v.unit, _statistic(v.stat, v.window)
                )
        return out

    def bound_channel(self, channel: str, bound: Mapping[str, object], loc: Loc) -> bool:
        if channel not in bound:
            self.issues.add(loc, f"channel {channel!r} is not bound on this element")
            return False
        return True

    def status(
        self, model: StatusModel | None, primary: str, bound: Mapping[str, object], loc: Loc
    ) -> StatusSpec:
        if model is None:
            return StatusSpec()
        rules: list[Rule] = []
        if not primary and model.from_ is None and (model.thresholds or model.map):
            self.issues.add(loc, "groups have no primary channel; give 'from'")
        source = model.from_ or primary
        if model.thresholds is not None or model.map is not None:
            self.bound_channel(source, bound, (*loc, "from") if model.from_ else loc)
        ref = ChannelRef(source)
        if model.thresholds is not None:
            if isinstance(model.thresholds, str):
                named = self.defs.thresholds.get(model.thresholds)
                if named is None:
                    self.issues.add(
                        (*loc, "thresholds"),
                        unknown("thresholds", model.thresholds, self.defs.thresholds),
                    )
                else:
                    rules.extend(named.rules(ref))
            else:
                rules.extend(_thresholds(model.thresholds).rules(ref))
        if isinstance(model.map, str):
            named_map = self.defs.maps.get(model.map)
            if named_map is None:
                self.issues.add((*loc, "map"), unknown("map", model.map, self.defs.maps))
            else:
                if model.default is not None:
                    named_map = StateMap(named_map.states, Status(model.default))
                rules.extend(named_map.rules(ref))
        elif model.map is not None:
            rules.extend(_state_map(model.map, model.default).rules(ref))
        for level in ("caution", "warning"):
            condition = getattr(model, level)
            where = (*loc, level)
            if isinstance(condition, AnyModel):
                when = self.exprs.disjunction(condition.any_, (*where, "any"), bound)
                rules.append(Rule(Status(level), when))
            elif condition is not None:
                rules.append(Rule(Status(level), self.exprs.conjunction(condition, where, bound)))
        for i, system in enumerate(model.systems):
            self.system(system, (*loc, "systems", i))
        for i, alert_id in enumerate(model.alerts):
            if alert_id not in self.alert_ids:
                known = sorted(self.alert_ids)
                self.issues.add((*loc, "alerts", i), unknown("alert", alert_id, known))
        return StatusSpec(tuple(rules), tuple(model.systems), tuple(model.alerts))

    def name(self, model: NameModel | None, loc: Loc) -> Name | None:
        if model is None:
            return None
        anchor = _anchor(model.anchor, (*loc, "anchor"), self.issues)
        return Name(model.text, anchor, model.along, model.offset)

    def readouts(
        self,
        models: list[ReadoutModel],
        bound: Mapping[str, object],
        loc: Loc,
        flow: bool | None = None,
    ) -> tuple[Readout, ...]:
        """Build readouts; ``flow`` is whether the line has a flow rule (``None``: not
        a line, so ``with_flow`` can't apply)."""
        out = []
        for i, r in enumerate(models):
            item = (*loc, i)
            self.bound_channel(r.value, bound, (*item, "value"))
            if r.with_flow and not flow:
                self.issues.add(
                    (*item, "with_flow"),
                    "'with_flow' needs a line with 'flow'"
                    if flow is False
                    else "'with_flow' applies to line readouts",
                )
            if not is_valid_format(r.format):
                self.issues.add(
                    (*item, "format"),
                    f"unknown format {r.format!r}; use one of {', '.join(sorted(FORMATS))} "
                    "or a format string like '{:.1f} V'",
                )
            anchor = _anchor(r.anchor, (*item, "anchor"), self.issues)
            out.append(
                Readout(
                    r.value,
                    r.format,
                    flow is not None if r.abs is None else r.abs,
                    anchor,
                    r.along,
                    r.offset,
                    r.with_flow,
                )
            )
        return tuple(out)

    def symbol(self, model: SymbolModel, loc: Loc) -> SymbolElement | None:
        spec = REGISTRY.get(model.type)
        glyph = self.defs.glyphs.get(model.type)
        if spec is None and glyph is None:
            known = [*BUILTIN_TYPES, *sorted(REGISTRY), *sorted(self.defs.glyphs)]
            self.issues.add(
                (*loc, "type"),
                unknown("type", model.type, known, otherwise="not a built-in type or a glyph"),
            )
            return None
        params: Mapping[str, object] = {}
        if glyph is not None:
            spec = glyph_spec(glyph)
            if model.params:
                self.issues.add((*loc, "params"), f"glyph {glyph.name!r} takes no params")
            params = {"glyph": glyph}
        assert spec is not None
        bound = self.bind(model, spec.channels, spec.required, loc)
        if glyph is None:
            try:
                params = spec.params(model.params)
            except ValueError as exc:
                self.issues.add((*loc, "params"), str(exc))
        element = SymbolElement(
            id=model.id,
            type=model.type,
            at=model.at,
            bind=bound,
            name=self.name(model.name, (*loc, "name")),
            status=self.status(model.status, spec.primary, bound, (*loc, "status")),
            readouts=self.readouts(model.readouts, bound, (*loc, "readouts")),
            orientation=Orientation(model.orientation),
            params=params,
        )
        return self.ports(element, model.ports, (*loc, "ports"))

    def ports[E: (SymbolElement, GroupElement)](
        self, element: E, raw: Mapping[str, PortModel], loc: Loc
    ) -> E:
        """``element`` with its port offsets, each checked to stay on its edge."""
        offsets: dict[str, float] = {}
        given: list[str] = []
        for name, port in raw.items():
            try:
                key = port_key(element, name)
            except ValueError as exc:
                self.issues.add((*loc, name), str(exc))
                continue
            offsets[key] = port.offset
            given.append(name)
        placed = replace(element, ports=offsets)
        for name in given:
            try:
                find_port(placed, name)
            except ValueError as exc:
                self.issues.add((*loc, name), str(exc))
        return placed

    def line(self, model: LineModel, loc: Loc) -> LineElement:
        bound = self.bind(model, LINE_CHANNELS, frozenset(), loc)
        flow = None
        if model.flow is not None:
            f = model.flow
            when = None
            back = LINE_BACK if LINE_BACK in bound else None
            if f.when is not None or f.any_ is not None:
                if back is not None:
                    self.issues.add(
                        (*loc, "flow"), f"a condition can't drive a two-way line ({LINE_BACK})"
                    )
                expr = ExprModel.model_construct(any_=f.any_, when=f.when)
                when = self.exprs.expr(expr, (*loc, "flow"), bound)
            else:
                self.bound_channel(f.from_, bound, (*loc, "flow", "from"))
            gate = (
                None
                if f.while_ is None
                else self.exprs.conjunction(f.while_, (*loc, "flow", "while"), bound)
            )
            arrow, along = f.arrow is not None, f.arrow.along if f.arrow else None
            flow = FlowSpec(f.from_, f.threshold, when, f.reverse, back, gate, arrow, along)
        self.pending.append(_PendingLine(model.id, model.from_, tuple(model.via), model.to, loc))
        return LineElement(
            id=model.id,
            bind=bound,
            name=self.name(model.name, (*loc, "name")),
            status=self.status(model.status, line_primary(bound), bound, (*loc, "status")),
            readouts=self.readouts(
                model.readouts, bound, (*loc, "readouts"), flow=model.flow is not None
            ),
            flow=flow,
            draw=LineDraw(model.draw),
            tag=None if model.tag is None else LineTag(model.tag.text, model.tag.along),
        )

    def group(self, model: GroupModel, loc: Loc) -> GroupElement | None:
        items: list[Element] = []
        seen: set[str] = set()
        for i, raw in enumerate(model.items):
            item_loc = (*loc, "items", i)
            if "at" in raw:
                self.issues.add((*item_loc, "at"), "items are positioned by the group's layout")
                continue
            merged = {**model.item_defaults, **raw, "at": [0, 0]}
            kind = merged.get("type")
            if kind not in (*REGISTRY, "tile", "group"):
                self.issues.add(
                    (*item_loc, "type"),
                    f"groups can contain symbols, tiles and groups, not {kind!r}",
                )
                continue
            if kind == "tile" and "id" not in merged and isinstance(merged.get("system"), str):
                merged["id"] = merged["system"]
            for item in self.element(merged, item_loc):
                if isinstance(item, (SymbolElement, GroupElement)) and item.ports:
                    self.issues.add(
                        (*item_loc, "ports"),
                        "items connect only through the group: give 'ports' on the group",
                    )
                if item.id in seen:
                    self.issues.add((*item_loc, "id"), f"duplicate item id {item.id!r}")
                seen.add(item.id)
                items.append(item)
        if not items:
            return None
        derived = self.derived(model, items, (*loc, "channels"))
        bound = dict.fromkeys(derived)
        layout = GridLayout(model.grid.columns, model.grid.gap, model.padding)
        group = _arrange(model.id, model.at, layout, items, frame=Frame(model.frame))
        group = replace(
            group,
            name=self.name(model.name, (*loc, "name")),
            channels=derived,
            status=self.status(model.status, "", bound, (*loc, "status")),
            readouts=self.readouts(model.readouts, bound, (*loc, "readouts")),
            over_lines=model.over_lines,
        )
        return self.ports(group, model.ports, (*loc, "ports"))

    def derived(
        self, model: GroupModel, items: Sequence[Element], loc: Loc
    ) -> dict[str, DerivedChannel]:
        available = set().union(*(_channels_of(i) for i in items))
        out = {}
        for name, raw in model.channels.items():
            d = validate(DerivedModel, raw, (*loc, name), self.issues)
            if d is None:
                continue
            if d.count is not None:
                out[name] = DerivedChannel(Aggregate.COUNT, d.count)
                continue
            aggregate, source = next(
                (Aggregate(k), v) for k in ("sum", "min", "max") if (v := getattr(d, k))
            )
            if source not in available:
                known = ", ".join(sorted(available)) or "none"
                self.issues.add(
                    (*loc, name, aggregate.value),
                    f"no item has channel {source!r}; item channels: {known}",
                )
            out[name] = DerivedChannel(aggregate, source)
        return out

    def element(self, raw: dict[str, Any], loc: Loc) -> list[Element]:
        """Build one YAML element."""
        kind = raw.get("type")
        if not isinstance(kind, str):
            self.issues.add((*loc, "type"), "every element needs a 'type'")
            return []
        built: Element | None = None
        match kind:
            case "text":
                if (text := validate(TextModel, raw, loc, self.issues)) is not None:
                    built = TextElement(text.id, text.at, text.text, text.align)
            case "line":
                if (line := validate(LineModel, raw, loc, self.issues)) is not None:
                    built = self.line(line, loc)
            case "tile":
                if (t := validate(TileModel, raw, loc, self.issues)) is not None:
                    self.system(t.system, (*loc, "system"))
                    tile_style = self.defs.style.system_tile
                    if t.label is not None and tile_lines(t.label, tile_style.chars) is None:
                        self.issues.add((*loc, "label"), _too_long(t.label, tile_style.chars))
                    built = TileElement(t.id, t.at, t.system, t.label, tile_style)
            case "node":
                if (node := validate(NodeModel, raw, loc, self.issues)) is not None:
                    built = NodeElement(node.id, node.at)
            case "group":
                if (g := validate(GroupModel, raw, loc, self.issues)) is not None:
                    built = self.group(g, loc)
            case "enclosure":
                if (enc := validate(EnclosureModel, raw, loc, self.issues)) is not None:
                    self.paddings[enc.id] = enc.padding
                    name = self.name(enc.name, (*loc, "name"))
                    built = EnclosureElement(
                        enc.id, tuple(enc.contains), name=name, over_lines=enc.over_lines
                    )
            case "alert_log":
                if (log := validate(LogModel, raw, loc, self.issues)) is not None:
                    for i, system in enumerate(log.systems):
                        self.system(system, (*loc, "systems", i))
                    built = LogElement(log.id, log.at, log.size, tuple(log.systems))
            case "alert_panel":
                if (panel := validate(AlertPanelModel, raw, loc, self.issues)) is not None:
                    for i, system in enumerate(panel.systems):
                        self.system(system, (*loc, "systems", i))
                    systems = tuple(panel.systems) or tuple(self.alerts.systems)
                    built = AlertPanelElement(panel.id, panel.at, panel.size, systems)
            case "room":
                if (room := validate(RoomModel, raw, loc, self.issues)) is not None:
                    status = self.status(room.status, "", {}, (*loc, "status"))
                    built = RoomElement(
                        room.id, tuple(room.points), room.name, room.label_at, status
                    )
            case "wall":
                if (wall := validate(WallModel, raw, loc, self.issues)) is not None:
                    built = WallElement(wall.id, tuple(wall.points), wall.exterior)
            case "tile_grid":
                self.issues.add(
                    (*loc, "type"),
                    "'tile_grid' is removed: use a group of tiles, with 'frame: none', "
                    "'padding: 0' and 'grid: {columns: N}'",
                )
            case _:
                if (symbol := validate(SymbolModel, raw, loc, self.issues)) is not None:
                    built = self.symbol(symbol, loc)
        return [] if built is None else [built]


def build_page(
    page_id: str, model: PageModel, shared: Defs, issues: Issues, alerts: Alerts | None = None
) -> Page:
    """Build a page, merging page-local ``defs`` over the shared ones (no redefinition).

    ``alerts`` supplies the systems and alert ids that tiles, the band
    (``annunciator``) and status may reference. The id ``title`` is the page's
    own title (drawn by the renderer).
    """
    defs = shared
    if model.defs is not None:
        house_wide = ("style", "stale_after", "average", "bridge_zero", "placeholders", "glyphs")
        for key in house_wide:
            if getattr(model.defs, key) is not None:
                issues.add(("defs", key), f"{key} is house-wide: set it in defs.yaml")
        for name, condition in model.defs.conditions.items():
            if condition.hold is not None:
                where = ("defs", "conditions", name, "for")
                issues.add(where, "a held condition is house-wide: define it in defs.yaml")
        local = build_defs(model.defs, issues, base=shared)
        defs, dupes = shared.merge(local)
        for dupe in dupes:
            issues.add(("defs", *dupe.split(".")), f"{dupe} is already defined in shared defs")
    builder = _ElementBuilder(defs, alerts or Alerts(), issues)
    elements: list[Element] = []
    locs: dict[str, Loc] = {}
    for i, raw in enumerate(model.elements):
        if raw.get("id") == "title":
            issues.add(
                ("elements", i, "id"),
                "the page draws its 'title:' now: drop this element (its text goes in "
                "'title:') or give it another id",
            )
            continue
        for element in builder.element(raw, ("elements", i)):
            if element.id in locs:
                issues.add(("elements", i, "id"), f"duplicate element id {element.id!r}")
            locs[element.id] = ("elements", i)
            elements.append(element)
    elements = _connect(elements, builder.pending, issues, locs, defs.style.junctions)
    elements = _enclose(elements, builder.paddings, issues, locs)
    for i, system in enumerate(model.annunciator):
        builder.system(system, ("annunciator", i))
    size = (model.canvas.width, model.canvas.height)
    return Page(page_id, model.title, *size, tuple(elements), tuple(model.annunciator))


def _enclose(
    elements: Sequence[Element],
    paddings: Mapping[str, float],
    issues: Issues,
    locs: Mapping[str, Loc],
) -> list[Element]:
    """Size each enclosure's frame to its members' boxes plus its padding.

    Members must be top-level elements with a box (symbols, groups, tiles,
    nodes), not lines, text, logs, floorplan shapes or other enclosures.
    """
    by_id = {e.id: e for e in elements}
    out: list[Element] = []
    for e in elements:
        if isinstance(e, EnclosureElement):
            loc = (*locs.get(e.id, ()), "contains")
            boxes = []
            for i, member_id in enumerate(e.members):
                member = by_id.get(member_id)
                box = (
                    None
                    if member is None or isinstance(member, EnclosureElement)
                    else element_box(member)
                )
                if member is None:
                    issues.add((*loc, i), unknown("element", member_id, by_id))
                elif box is None:
                    issues.add(
                        (*loc, i),
                        f"{member_id!r} can't be enclosed: enclose symbols, groups, tiles or nodes",
                    )
                else:
                    boxes.append(box)
            if boxes:
                pad = paddings.get(e.id, 0.0)
                left = min(b.left for b in boxes) - pad
                top = min(b.top for b in boxes) - pad
                right = max(b.right for b in boxes) + pad
                bottom = max(b.bottom for b in boxes) + pad
                e = replace(e, at=(left, top), size=(right - left, bottom - top))
        out.append(e)
    return out


def _channels_of(element: Element) -> set[str]:
    """Channels an item exposes to its group: bound symbol channels or derived ones."""
    match element:
        case SymbolElement():
            return set(element.bind)
        case GroupElement():
            return set(element.channels)
        case _:
            return set()


def _rename(element: Element, prefix: str) -> Element:
    """Scope an item's id (and, for groups, its items' ids) under ``prefix``."""
    renamed = replace(element, id=f"{prefix}.{element.id}")
    if isinstance(renamed, GroupElement):
        renamed = replace(renamed, items=tuple(_rename(i, prefix) for i in renamed.items))
    return renamed


def _translate(element: Element, dx: float, dy: float) -> Element:
    """Move an item (and a group's items) by (dx, dy)."""
    if isinstance(element, GroupElement):
        return replace(
            element,
            at=(element.at[0] + dx, element.at[1] + dy),
            items=tuple(_translate(i, dx, dy) for i in element.items),
        )
    if isinstance(element, (SymbolElement, TileElement, NodeElement)):
        return replace(element, at=(element.at[0] + dx, element.at[1] + dy))
    return element


def _arrange(
    group_id: str,
    origin: Point,
    layout: GridLayout,
    items: Sequence[Element],
    frame: Frame,
) -> GroupElement:
    """Lay ``items`` out in a grid of cells sized to the largest item, centering each.

    ``origin`` is the group's top-left; item ids are scoped under ``group_id``.
    """
    boxes = [element_box(i) for i in items]
    cell_w = max((b.right - b.left for b in boxes if b), default=0.0)
    cell_h = max((b.bottom - b.top for b in boxes if b), default=0.0)
    pad, (gx, gy) = layout.padding, layout.gap
    inner = (origin[0] + pad, origin[1] + pad)
    centers = grid_centers(inner, len(items), layout.columns, (cell_w, cell_h), layout.gap)
    placed = []
    for item, box, (cx, cy) in zip(items, boxes, centers, strict=True):
        moved = item if box is None else _translate(item, cx - box.cx, cy - box.cy)
        placed.append(_rename(moved, group_id))
    columns = min(layout.columns, len(items))
    rows = -(-len(items) // layout.columns)
    size = (
        2 * pad + columns * cell_w + (columns - 1) * gx,
        2 * pad + rows * cell_h + (rows - 1) * gy,
    )
    return GroupElement(group_id, origin, size, layout, tuple(placed), frame)


#: Lines attached to a node at which a junction dot is drawn.
JUNCTION_DEGREE = 3


def _endpoint(
    end: Endpoint,
    by_id: Mapping[str, Element],
    loc: Loc,
    issues: Issues,
    line_id: str,
    attached: dict[str, list[str]],
) -> Port | None:
    if not isinstance(end, str):
        return Port(end)
    owner = _item_owner(end, by_id)
    if owner is not None:
        issues.add(
            loc,
            f"cannot connect to {end!r}: items of group {owner.id!r} connect only "
            f"through the group; use '{owner.id}.<port>'",
        )
        return None
    if end in by_id:
        target, port = by_id[end], None
    else:
        element_id, _, port_name = end.rpartition(".")
        if element_id not in by_id:
            otherwise = "use a node id or 'element.port'"
            issues.add(
                loc, unknown("element", element_id or end, by_id, otherwise=otherwise, listed=False)
            )
            return None
        target, port = by_id[element_id], port_name
    try:
        found = find_port(target, port)
    except ValueError as exc:
        issues.add(loc, str(exc))
        return None
    if isinstance(target, NodeElement):
        attached.setdefault(target.id, []).append(line_id)
    return found


def _item_ids(group: GroupElement) -> Iterator[str]:
    for item in group.items:
        yield item.id
        if isinstance(item, GroupElement):
            yield from _item_ids(item)


def _item_owner(end: str, by_id: Mapping[str, Element]) -> GroupElement | None:
    """The top-level group whose item ``end`` names (``item`` or ``item.port``), if any."""
    for group in by_id.values():
        if isinstance(group, GroupElement):
            ids = set(_item_ids(group))
            if end in ids or end.rpartition(".")[0] in ids:
                return group
    return None


def _names_element(ref: object, by_id: Mapping[str, Element]) -> bool:
    """Whether a binding refers to another element's channel (before or after conversion)."""
    if isinstance(ref, ElementRef):
        return True
    return isinstance(ref, EntityRef) and ref.entity_id.rpartition(".")[0] in by_id


def _element_bindings(
    element: LineElement | SymbolElement,
    by_id: Mapping[str, Element],
    issues: Issues,
    loc: Loc,
) -> dict[str, Binding]:
    """Turn bindings that name another element's channel (``array.power``) into ElementRefs.

    A binding is an element channel when the part before its last dot is a
    top-level element id. The target must be a symbol or group exposing that
    channel, and the channel must not itself bind another element (no chains).
    """
    out: dict[str, Binding] = {}
    for name, ref in element.bind.items():
        target_id, _, channel = (
            ref.entity_id.rpartition(".") if isinstance(ref, EntityRef) else ("", "", "")
        )
        target = by_id.get(target_id)
        if target is None or not isinstance(ref, EntityRef) or ref.attribute is not None:
            out[name] = ref
            continue
        where = (*loc, "bind", name)
        if ref.scale != 1.0 or ref.unit is not None:
            issues.add(where, "'scale' and 'unit' apply to entity bindings, not element channels")
        if not isinstance(target, (SymbolElement, GroupElement)):
            issues.add(where, f"{target_id!r} has no channels to bind to")
        elif channel not in _channels_of(target):
            known = ", ".join(sorted(_channels_of(target))) or "none"
            issues.add(where, f"{target_id!r} has no channel {channel!r}; expected: {known}")
        elif isinstance(target, SymbolElement) and _names_element(target.bind.get(channel), by_id):
            issues.add(
                where, f"{target_id}.{channel} is itself bound to an element; bind to the source"
            )
        out[name] = ElementRef(target_id, channel)
    return out


def _connect(
    elements: Sequence[Element],
    pending: Sequence[_PendingLine],
    issues: Issues,
    locs: Mapping[str, Loc],
    junctions: bool = True,
) -> list[Element]:
    """Resolve line endpoints to points and mark junction nodes (unless ``junctions``
    is off)."""
    by_id = {e.id: e for e in elements}
    attached: dict[str, list[str]] = {}
    points: dict[str, tuple[Point, ...]] = {}
    for line in pending:
        start = _endpoint(line.start, by_id, (*line.loc, "from"), issues, line.id, attached)
        end = _endpoint(line.end, by_id, (*line.loc, "to"), issues, line.id, attached)
        if start is None or end is None:
            continue
        if line.via:
            points[line.id] = (start.point, *line.via, end.point)
        else:
            points[line.id] = route(start, end)
    out: list[Element] = []
    for e in elements:
        if isinstance(e, (LineElement, SymbolElement)):
            bind = _element_bindings(e, by_id, issues, locs.get(e.id, ()))
            e = replace(e, bind=bind)
        if isinstance(e, LineElement) and e.id in points:
            e = replace(e, points=points[e.id])
        elif isinstance(e, NodeElement) and e.id in attached:
            lines = tuple(attached[e.id])
            e = replace(e, junction=junctions and len(lines) >= JUNCTION_DEGREE, lines=lines)
        out.append(e)
    return out


# --- displays -------------------------------------------------------------------------------


def build_displays(
    model: DisplaysModel,
    page_ids: Collection[str],
    issues: Issues,
    themes: Mapping[str, Theme] = THEMES,
) -> dict[str, Display]:
    """Build displays; their themes and pages must exist. ``home`` (default: the first
    of ``pages``) is always selectable."""
    out = {}
    for display_id, d in model.displays.items():
        loc: Loc = ("displays", display_id)
        if d.theme not in THEMES:
            issues.add((*loc, "theme"), unknown("theme", d.theme, THEMES))
        if d.home is None and not d.pages:
            issues.add(loc, "give 'pages' (the first is home), or 'home'")
            continue
        home = d.home or d.pages[0]
        checks: list[tuple[Loc, str]] = [((*loc, "home"), d.home)] if d.home else []
        if d.alerts_page is not None:
            checks.append(((*loc, "alerts_page"), d.alerts_page))
        checks += [((*loc, "pages", i), page) for i, page in enumerate(d.pages)]
        for where, page in checks:
            if page not in page_ids:
                issues.add(where, unknown("page", page, sorted(page_ids)))
        if d.panel is not None:
            _check_panel(loc, d.theme, d.panel, issues, themes)
        still = d.panel is not None or (
            d.theme in THEMES and not THEMES[d.theme].attention.animated
        )
        if d.attention and still:
            issues.add((*loc, "attention"), "attention is for browser displays (lcd, mirror)")
        refresh, average = _timing(d, loc, issues)
        alerts_page = d.alerts_page or home
        pages = (home, *(p for p in d.pages if p != home))
        if alerts_page not in pages:
            pages = (*pages, alerts_page)
        out[display_id] = Display(
            display_id,
            d.theme,
            d.size[0],
            d.size[1],
            home,
            pages,
            alerts_page,
            d.panel,
            refresh,
            average,
            AttentionKind(d.attention) if d.attention else None,
        )
    return out


#: Longest averaging window.
MAX_AVERAGE = timedelta(hours=1)


def _timing(d: DisplayModel, loc: Loc, issues: Issues) -> tuple[timedelta | None, timedelta | None]:
    """A display's refresh period (panels only) and averaging window (``None``: live).

    An e-paper panel averages over its refresh period unless ``average`` says
    otherwise; other displays are live unless given an ``average``.
    """
    refresh = average = None
    if d.panel is None:
        if d.refresh is not None:
            issues.add(
                (*loc, "refresh"), "refresh is for displays with a panel, which fetch on a timer"
            )
    else:
        profile = PANELS.get(d.panel, MONO)  # an unknown panel is reported already
        refresh = d.refresh or profile.refresh
        if refresh < profile.min_refresh:
            shortest = f"{profile.min_refresh.seconds}s"
            issues.add((*loc, "refresh"), f"refresh must be at least {shortest}")
        average = None if profile.live else refresh
    if d.average is not None:
        average = d.average
    if average is not None and average > MAX_AVERAGE:
        issues.add((*loc, "average"), "average must be at most 1h")
    return refresh, average or None


def _check_panel(
    loc: Loc, theme: str, panel: str, issues: Issues, themes: Mapping[str, Theme]
) -> None:
    """The panel profile must exist and show every color the theme draws (in the
    house's colors)."""
    profile = PANELS.get(panel)
    if profile is None:
        issues.add((*loc, "panel"), unknown("panel", panel, PANELS))
        return
    if theme not in themes:
        return
    missing = profile.unsupported(themes[theme])
    if missing:
        issues.add(
            (*loc, "panel"),
            f"panel {panel!r} cannot show theme {theme!r} (colors {', '.join(sorted(missing))});"
            " use a theme drawn in the panel's colors, such as eink_mono",
        )


# --- alerts -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Alerts:
    """Systems, links (name -> the condition holding while it is up) and alert
    definitions, in file order."""

    systems: Mapping[str, System] = field(default_factory=dict)
    alerts: tuple[AlertDef, ...] = ()
    logged: tuple[LoggedEntity, ...] = ()
    links: Mapping[str, AnyOf] = field(default_factory=dict)

    def by_id(self) -> Mapping[str, AlertDef]:
        """Alerts keyed by id."""
        return {a.id: a for a in self.alerts}


_CONDITIONS = ("any", "when", "levels")


def _filled(items: list[Any], entity: str) -> list[Any]:
    """Condition items with ``entity`` set on those that name no subject (into ``all``)."""
    out = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("all"), list):
            item = {**item, "all": _filled(item["all"], entity)}
        elif isinstance(item, dict) and not {"entity", "channel"} & item.keys():
            item = {**item, "entity": entity}
        out.append(item)
    return out


def _instanced(key: str, value: Any, instance: InstanceModel, sep: str = " ") -> Any:
    """An alert's ``any``, ``when``, ``clear`` or ``levels`` for one instance: its entity filled
    into items without one, and each level's own label and message ending like the
    instance's (the label after ``sep``)."""
    if key == "levels" and isinstance(value, list):
        out = []
        for level in value:
            if isinstance(level, dict):
                level = {k: _instanced(k, v, instance, sep) for k, v in level.items()}
                if isinstance(level.get("short"), str):
                    level["short"] = f"{level['short']}{sep}{instance.short}"
                if isinstance(level.get("message"), str):
                    level["message"] = f"{level['message']}: {instance.name or instance.short}"
            out.append(level)
        return out
    if key in ("any", "when", "clear") and instance.entity is not None and isinstance(value, list):
        return _filled(value, instance.entity)
    return value


def _too_long(label: str, chars: int) -> str:
    shown = label.replace("\n", " / ")
    return (
        f"tile label {shown!r} doesn't fit a tile (at most {chars} characters a line,"
        " two lines split at a space)"
    )


def _instance_sep(short: str, base: dict[str, Any], each: list[Any], chars: int) -> str:
    """How a parameterized alert's labels join the instance's: a space, or a line
    break for all of its instances when any joined label wouldn't fit a tile."""
    levels = base.get("levels")
    prefixes = [short] + [
        lv["short"]
        for lv in (levels if isinstance(levels, list) else [])
        if isinstance(lv, dict) and isinstance(lv.get("short"), str)
    ]
    shorts = [i["short"] for i in each if isinstance(i, dict) and isinstance(i.get("short"), str)]
    long = any(len(f"{p} {s}") > chars for p in prefixes for s in shorts)
    return "\n" if long else " "


def _expanded(
    raws: list[dict[str, Any]], issues: Issues, chars: int
) -> Iterator[tuple[dict[str, Any], Loc, AlertTile | None]]:
    """Each raw alert with its location, a parameterized one (with ``each``) as one
    plain alert per instance: id ``<id>.<short>``, message ``<message>: <name>``,
    tile label ``<short> <instance short>`` (on two lines for every instance if
    one of them wouldn't fit on one), sharing one ``AlertTile``."""
    for i, raw in enumerate(raws):
        loc: Loc = ("alerts", i)
        if "each" not in raw:
            yield raw, loc, None
            continue
        base = {k: v for k, v in raw.items() if k != "each"}
        each, alert_id, message = raw["each"], raw.get("id"), raw.get("message")
        if not isinstance(alert_id, str) or not isinstance(message, str):
            validate(AlertModel, base, loc, issues)  # reports what's missing
            continue
        if not isinstance(each, list) or not each:
            issues.add((*loc, "each"), "'each' lists the alert's instances")
            continue
        short = str(base.get("short") or message)
        tile = AlertTile(alert_id, short)
        sep = _instance_sep(short, base, each, chars)
        for j, item in enumerate(each):
            where: Loc = (*loc, "each", j)
            instance = validate(InstanceModel, item, where, issues)
            if instance is None:
                continue
            own = {"any": instance.any_, "when": instance.when}
            condition = {k: v for k, v in own.items() if v is not None}
            if condition and _CONDITIONS & base.keys():
                issues.add(where, "give the condition on the alert or on each instance, not both")
                continue
            if instance.severity is not None and "levels" in base:
                issues.add((*where, "severity"), "an alert with 'levels' has no 'severity'")
                continue
            condition = condition or {k: base[k] for k in _CONDITIONS if k in base}
            condition = {k: _instanced(k, v, instance, sep) for k, v in condition.items()}
            rest = {
                k: _instanced(k, v, instance, sep) for k, v in base.items() if k not in _CONDITIONS
            }
            rest |= {k: item[k] for k in ("severity", "for") if k in item}  # the instance's own
            yield (
                {
                    **rest,
                    **condition,
                    "id": f"{alert_id}.{instance.short.lower().replace(' ', '_')}",
                    "message": f"{message}: {instance.name or instance.short}",
                    "short": f"{short}{sep}{instance.short}",
                },
                where,
                tile,
            )


def build_alerts(model: AlertsModel, defs: Defs, issues: Issues) -> Alerts:
    """Build alerts; conditions may use only ``entity`` references and defs conditions.

    A parameterized alert (with ``each``) becomes one alert per instance, all
    lighting one shared tile (see ``_expanded``).
    """
    systems: dict[str, System] = {}
    for i, sid in enumerate(model.systems):
        if sid in systems:
            issues.add(("systems", i), f"system {sid!r} is listed twice")
        systems[sid] = System(sid, sid)
    exprs = _Exprs({}, defs.conditions, issues)
    links = {
        name: exprs.expr(link, ("links", name), NO_CHANNELS) for name, link in model.links.items()
    }
    alerts: list[AlertDef] = []
    seen: set[str] = set()
    chars = defs.style.alert_chars
    for raw, loc, tile in _expanded(model.alerts, issues, chars):
        a = validate(AlertModel, raw, loc, issues)
        if a is None:
            continue
        if a.id in seen:
            issues.add((*loc, "id"), f"duplicate alert id {a.id!r}")
        seen.add(a.id)
        _check_system(a.system, systems, (*loc, "system"), issues)
        levels = tuple(
            Level(
                Severity(lv.severity),
                exprs.expr(lv, (*loc, "levels", j), NO_CHANNELS),
                lv.message or "",
                lv.short or "",
            )
            for j, lv in enumerate(a.levels or ())
        )
        if levels:
            severity = min((lv.severity for lv in levels), key=lambda s: s.rank)
            condition = AnyOf(tuple(term for lv in levels for term in lv.condition.terms))
        else:
            assert a.severity is not None  # the model requires one form or the other
            severity, condition = Severity(a.severity), exprs.expr(a, loc, NO_CHANNELS)
        alert = AlertDef(
            a.id,
            severity,
            a.system,
            a.message,
            condition,
            a.hold or timedelta(0),
            a.life_safety,
            a.short or "",
            tile,
            levels,
            a.escalate,
            None if a.clear is None else exprs.conjunction(a.clear, (*loc, "clear"), NO_CHANNELS),
            tuple(a.requires),
        )
        for j, link in enumerate(a.requires):
            if link not in model.links:
                otherwise = "" if model.links else "none defined under 'links'"
                issues.add(
                    (*loc, "requires", j), unknown("link", link, model.links, otherwise=otherwise)
                )
        if a.escalate is not None and severity is Severity.WARNING:
            issues.add(
                (*loc, "escalate"), "a warning can't escalate (only an advisory or a caution)"
            )
        labels = [((*loc, "short" if a.short else "message"), alert.label)]
        labels += [((*loc, "levels", j, "short"), lv.short) for j, lv in enumerate(levels)]
        for where, label in labels:
            if tile_lines(label, chars) is None:
                issues.add(where, _too_long(label, chars) + ": give a shorter 'short'")
        alerts.append(alert)
    logged = []
    for i, entry in enumerate(model.log):
        _check_system(entry.system, systems, ("log", i, "system"), issues)
        logged.append(LoggedEntity(entry.entity, entry.label, entry.system))
    return Alerts(systems, tuple(alerts), tuple(logged), links)
