"""Pure page rendering: (page, state, theme, target) -> SVG string."""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from mfdhome.conditions.evaluate import holds
from mfdhome.conditions.values import Value
from mfdhome.layout.anchors import (
    LINE_GAP,
    SYMBOL_GAP,
    Anchor,
    Box,
    Placement,
    default_line_anchor,
    place_stack,
)
from mfdhome.layout.path import Point, point_along
from mfdhome.model.binding import Status
from mfdhome.model.page import (
    AlertPanelElement,
    Element,
    EnclosureElement,
    Frame,
    GroupElement,
    LineDraw,
    LineElement,
    LogElement,
    Name,
    NodeElement,
    Page,
    Readout,
    RoomElement,
    SymbolElement,
    TextElement,
    TileElement,
    WallElement,
)
from mfdhome.model.state import StateSnapshot
from mfdhome.model.style import DEFAULT_STYLE, Style
from mfdhome.render.alerts import NO_ALERTS, SEVERITY_STATUS, AlertView
from mfdhome.render.annunciator import alert_panel, band
from mfdhome.render.controls import Controls, banner_box, soft_keys
from mfdhome.render.log import alert_log
from mfdhome.render.resolve import Resolver
from mfdhome.symbols import svg
from mfdhome.symbols.floorplan import room, wall
from mfdhome.symbols.format import format_value
from mfdhome.symbols.geometry import element_box
from mfdhome.symbols.line import Flow, arrow_center, arrow_reach, line, tag_plate
from mfdhome.symbols.registry import LINE_BACK, LINE_NUMERIC, SymbolInput, symbol_spec
from mfdhome.symbols.style import dotted, font
from mfdhome.symbols.tile import (
    ATTENTION_CLASS,
    RING_OUTSET,
    STAMP_WIDTH,
    TILE_HEIGHT,
    TileLook,
    banner,
    banner_strip,
    stamp,
    tile,
)
from mfdhome.symbols.tile import caption as draw_caption
from mfdhome.themes.target import Target
from mfdhome.themes.theme import AttentionKind, Theme

logger = logging.getLogger(__name__)

SVG_NS = "http://www.w3.org/2000/svg"


@dataclass(frozen=True)
class _Label:
    text: str
    size: float
    color: str
    anchor: Anchor
    along: float
    offset: tuple[float, float]


@dataclass(frozen=True)
class _Ctx:
    """Everything element rendering needs. ``grow`` is how much taller the canvas is
    than the page (on a display proportionally taller); ``style`` the house's."""

    state: StateSnapshot
    theme: Theme
    alerts: AlertView
    resolver: Resolver
    grow: float = 0.0
    style: Style = DEFAULT_STYLE


def _text(placement: Placement, content: str, size: float, color: str, theme: Theme) -> str:
    return svg.element(
        "text",
        {
            "x": placement.x,
            "y": placement.y,
            "text-anchor": placement.text_anchor,
            "dominant-baseline": placement.baseline,
            **font(theme, size, color),
        },
        [svg.text(content)],
    )


def _collect_labels(
    name: Name | None,
    readouts: Sequence[Readout],
    values: Mapping[str, Value],
    status: Status,
    theme: Theme,
    default_name: Callable[[float], Anchor],
    default_readout: Callable[[Readout], Anchor],
) -> list[_Label]:
    labels = []
    if name is not None:
        anchor = name.anchor or default_name(name.along)
        labels.append(
            _Label(
                name.text, theme.label_font_size, theme.text_color, anchor, name.along, name.offset
            )
        )
    for r in readouts:
        text = format_value(values[r.channel], r.format, absolute=r.absolute)
        anchor = r.anchor or default_readout(r)
        labels.append(
            _Label(text, theme.font_size, theme.text_in(status), anchor, r.along, r.offset)
        )
    return labels


def _draw_labels(
    labels: Sequence[_Label], box_at: Callable[[float], Box], gap: float, theme: Theme
) -> list[str]:
    """Stack labels sharing an anchor (and position along a line), in order."""
    groups: dict[tuple[Anchor, float], list[_Label]] = {}
    for label in labels:
        groups.setdefault((label.anchor, label.along), []).append(label)
    parts = []
    for (anchor, along), group in groups.items():
        placements = place_stack(box_at(along), anchor, [g.size for g in group], gap)
        for label, p in zip(group, placements, strict=True):
            dx, dy = label.offset
            moved = Placement(p.x + dx, p.y + dy, p.text_anchor, p.baseline)
            parts.append(_text(moved, label.text, label.size, label.color, theme))
    return parts


def _render_symbol(element: SymbolElement, c: _Ctx) -> str:
    theme = c.theme
    spec = symbol_spec(element.type, element.params)
    resolved = c.resolver.element(element)
    assert resolved is not None
    status, values = resolved.status, resolved.values
    body = spec.draw(
        SymbolInput(
            element.at, element.orientation, status, values, element.params, frozenset(element.bind)
        ),
        theme,
    )
    box = spec.bounds(element.at, element.orientation, element.params)
    labels = _collect_labels(
        element.name,
        element.readouts,
        values,
        status,
        theme,
        default_name=lambda _: Anchor.TOP_CENTER,
        default_readout=lambda _: Anchor.BOTTOM_CENTER,
    )
    return body + "".join(_draw_labels(labels, lambda _: box, SYMBOL_GAP, theme))


def _flow(
    element: LineElement, values: Mapping[str, Value], resolver: Resolver
) -> tuple[Flow | None, Flow | None]:
    """Which way the line flows now, and a two-way line's flow the other way: from
    its condition, from its rate's sign, or from each direction's rate (none at
    all while its gate fails)."""
    spec = element.flow
    if spec is None:
        return None, None
    forward, backward = (
        (Flow.REVERSE, Flow.FORWARD) if spec.reverse else (Flow.FORWARD, Flow.REVERSE)
    )

    def flowing(channel: str) -> float | None:
        rate = values[channel].number
        return None if rate is None or abs(rate) <= spec.threshold else rate

    if spec.when is not None:
        return (forward if holds(spec.when, resolver.context(element.bind)) else None), None
    if spec.gate is not None and not holds(spec.gate, resolver.context(element.bind)):
        return None, None
    rate = flowing(spec.channel)
    if spec.back is not None:
        back = flowing(spec.back)
        return (None if rate is None else forward), (None if back is None else backward)
    if rate is None:
        return None, None
    return (forward if rate > 0 else backward), None


def _render_line(element: LineElement, c: _Ctx) -> tuple[str, str, str]:
    """The line's casing and bore layers and its body (core or stroke, arrows, labels)."""
    theme = c.theme
    resolved = c.resolver.element(element)
    assert resolved is not None
    status, values = resolved.status, resolved.values
    flow, back = _flow(element, values, c.resolver)
    if (flow is not None or back is not None) and status is Status.NORMAL:
        status = Status.ACTIVE
    two_way = element.flow is not None and element.flow.back is not None

    def default_anchor(along: float, backward: bool = False) -> Anchor:
        return default_line_anchor(point_along(element.points, along)[1], backward)

    def readout_anchor(r: Readout) -> Anchor:
        return default_anchor(r.along, two_way and r.channel == LINE_BACK)

    # A two-way line's forward arrow sits on its first readout's side, its
    # backward arrow on the other side, each beneath its direction's readout.
    readout = element.readouts[0] if element.readouts else None
    avoid = None
    if two_way and readout is None:
        avoid = _toward(default_anchor(0.5, backward=True))
    elif two_way and readout is not None:
        toward = _toward(readout.anchor or readout_anchor(readout))
        avoid = toward if readout.channel == LINE_BACK else (-toward[0], -toward[1])
    elif readout is not None and readout.anchor:
        avoid = _toward(readout.anchor)
    nodes = [
        n.at
        for n in c.resolver.by_id.values()
        if isinstance(n, NodeElement) and element.id in n.lines
    ]
    parts = line(
        element.points,
        status,
        flow,
        theme,
        element.draw,
        element.id,
        arrow_at=_arrow_at(element),
        arrow_avoid=avoid,
        back=back,
        joined=(element.points[0] in nodes, element.points[-1] in nodes)
        if element.points
        else (False, False),
        arrows=element.flow is None or element.flow.arrow,
    )

    def box_at(along: float) -> Box:
        return Box.point(*point_along(element.points, along)[0])

    # Readouts that go with the arrows show only while their direction flows (the
    # arrow keeps its place by the first readout either way).
    shown = [
        r
        for r in element.readouts
        if not r.with_flow or (back if two_way and r.channel == LINE_BACK else flow) is not None
    ]
    labels = _collect_labels(
        element.name, shown, values, status, theme, default_anchor, readout_anchor
    )
    # A two-way line's labels clear the harpoons on both sides.
    edge = arrow_reach(parts.half_width) if two_way else parts.half_width
    gap = max(LINE_GAP, edge + LABEL_CLEARANCE)
    tag = (
        tag_plate(
            point_along(element.points, element.tag.along)[0], element.tag.text, status, theme
        )
        if element.tag is not None and len(element.points) >= 2
        else ""
    )
    body = parts.body + tag + "".join(_draw_labels(labels, box_at, gap, theme))
    return parts.casing, parts.bore, body


def _arrow_at(element: LineElement) -> float | None:
    """Where along ``element`` its flow arrow goes: where its ``flow`` places it;
    else level with the first readout (on the other side of the line); with no
    readout but a service tag, in the other half from the tag; else ``None``
    (the middle of the longest segment)."""
    if element.flow is not None and element.flow.along is not None:
        return element.flow.along
    if element.readouts:
        return element.readouts[0].along
    if element.tag is not None:
        return 0.75 if element.tag.along < 0.5 else 0.25
    return None


def hidden_arrows(page: Page, theme: Theme) -> list[str]:
    """Lines on ``page`` whose flow arrow would fall under a group frame drawn over
    the lines (where it can't be seen), each as a message for ``check``."""
    frames = [
        (e.id, box)
        for e in page.elements
        if isinstance(e, GroupElement) and e.over_lines and e.frame is Frame.OUTLINE
        if (box := element_box(e)) is not None
    ]
    out = []
    for e in page.elements:
        if not isinstance(e, LineElement) or e.flow is None or not e.flow.arrow:
            continue
        if len(e.points) < 2:
            continue
        half = (theme.casing_width if e.draw is LineDraw.CASED else theme.line_width) / 2
        x, y = arrow_center(e.points, _arrow_at(e), half)
        for group, box in frames:
            if box.left <= x <= box.right and box.top <= y <= box.bottom:
                out.append(
                    f"line {e.id!r}: its flow arrow is hidden under group {group!r}'s frame;"
                    " move it with 'flow: {arrow: {along: ...}}' or drop it with"
                    " 'flow: {arrow: false}'"
                )
    return out


def _toward(anchor: Anchor) -> Point:
    """The direction from a line to text at ``anchor`` (e.g. up for ``top``)."""
    x = {"left": -1.0, "center": 0.0, "right": 1.0}[anchor.column]
    y = {"top": -1.0, "center": 0.0, "bottom": 1.0}[anchor.row]
    return (x, y)


#: Minimum space between a line's edge and its labels.
LABEL_CLEARANCE = 8.0


def _render_tile(element: TileElement, c: _Ctx) -> str:
    theme, alerts = c.theme, c.alerts
    view = alerts.system(element.system, c.state)
    system = alerts.systems.get(element.system)
    label = element.label or (system.label if system else element.system)
    look = TileLook(
        status=None if view.severity is None else SEVERITY_STATUS[view.severity],
        cleared=view.cleared,
        attention=view.unacknowledged,
        unavailable=view.unavailable,
    )
    ack = [a.id for a in alerts.in_system(element.system)]
    return tile(element.at[0], element.at[1], label, look, theme, ack, element.style)


def _frame(box: Box, status: Status, theme: Theme, quiet: str, fill: str = "none") -> str:
    """A container's frame: in ``quiet`` while normal, in the status color otherwise,
    filled with ``fill``."""
    calm = status in (Status.NORMAL, Status.ACTIVE)
    return svg.rect(
        box.left,
        box.top,
        box.right - box.left,
        box.bottom - box.top,
        {
            "fill": fill,
            "stroke": quiet if calm else theme.color(status),
            "stroke-width": theme.symbol_stroke_width * theme.weight(status),
            **(dotted(theme) if status is Status.UNAVAILABLE else {}),
        },
    )


def _container_labels(
    element: GroupElement | EnclosureElement, status: Status, values: Mapping[str, Value], c: _Ctx
) -> list[str]:
    box = element_box(element)
    assert box is not None
    readouts = element.readouts if isinstance(element, GroupElement) else ()
    labels = _collect_labels(
        element.name,
        readouts,
        values,
        status,
        c.theme,
        default_name=lambda _: Anchor.TOP_CENTER,
        default_readout=lambda _: Anchor.BOTTOM_CENTER,
    )
    return _draw_labels(labels, lambda _: box, SYMBOL_GAP, c.theme)


def _render_group(element: GroupElement, c: _Ctx) -> str:
    """Frame (status-colored when not normal), items, then name and readouts. The
    frame is filled with the background, so lines it draws over pass out of sight
    beneath it, whatever its status."""
    resolved = c.resolver.element(element)
    assert resolved is not None
    box = element_box(element)
    assert box is not None
    parts = []
    if element.frame is Frame.OUTLINE:
        parts.append(_frame(box, resolved.status, c.theme, c.theme.dim, c.theme.background))
    parts.extend(_render_layers(item, c)[2] for item in element.items)
    parts.extend(_container_labels(element, resolved.status, resolved.values, c))
    return "".join(parts)


def _render_enclosure(element: EnclosureElement, c: _Ctx) -> str:
    """Frame and name; the members draw themselves. A cabinet is structure, so while
    normal its frame takes the structure color (which shows on paper, unlike dim).
    Unlike a group's, it isn't filled: its members draw before it."""
    resolved = c.resolver.element(element)
    assert resolved is not None
    box = element_box(element)
    assert box is not None
    return _frame(box, resolved.status, c.theme, c.theme.structure_color) + "".join(
        _container_labels(element, resolved.status, {}, c)
    )


def render_element(
    element: Element,
    state: StateSnapshot,
    theme: Theme,
    alerts: AlertView = NO_ALERTS,
    style: Style = DEFAULT_STYLE,
) -> str:
    """Render one element on its own: any underlays (a line's casing and bore), then
    its group."""
    casing, bore, group = _render_layers(
        element, _Ctx(state, theme, alerts, Resolver(state, alerts), style=style)
    )
    return casing + bore + group


def _render_layers(element: Element, c: _Ctx) -> tuple[str, str, str]:
    """An element's underlays (a line's casing and bore, each tagged with ``data-for``)
    and its group (tagged with its id)."""
    theme = c.theme
    casing = bore = ""
    match element:
        case SymbolElement():
            body = _render_symbol(element, c)
        case LineElement():
            shell, hollow, body = _render_line(element, c)
            if shell:
                casing = svg.element("g", {"data-for": element.id}, [shell])
            if hollow:
                bore = svg.element("g", {"data-for": element.id}, [hollow])
        case GroupElement():
            body = _render_group(element, c)
        case EnclosureElement():
            body = _render_enclosure(element, c)
        case TextElement():
            body = _text(
                Placement(element.at[0], element.at[1], element.align, None),
                element.text,
                theme.label_font_size,
                theme.text_color,
                theme,
            )
        case TileElement():
            body = _render_tile(element, c)
        case NodeElement():
            body = _render_node(element, c)
        case LogElement():
            body = alert_log(element, c.alerts, theme)
        case AlertPanelElement():
            body = alert_panel(element, c.alerts, c.state, theme, c.grow, c.style)
        case RoomElement():
            resolved = c.resolver.element(element)
            status = Status.NORMAL if resolved is None else resolved.status
            body = room(element.points, element.name, element.label_at, status, theme)
        case WallElement():
            body = wall(element.points, element.exterior, theme)
    return casing, bore, svg.element("g", {"id": element.id}, [body])


#: Junction dot radius as a multiple of the theme's line width; when it shows
#: no data, its ring's width.
JUNCTION_RADIUS = 1.5
JUNCTION_RING = 0.5


def _render_node(element: NodeElement, c: _Ctx) -> str:
    """A junction's dot: solid, or a ring in the no-data color when every line
    meeting there has no data (a dot can't be dotted)."""
    if not element.junction:
        return ""
    theme = c.theme
    radius = theme.line_width * JUNCTION_RADIUS
    lines = [c.resolver.by_id[line_id] for line_id in element.lines]
    resolved = [c.resolver.element(line) for line in lines]
    if resolved and all(r is not None and r.status is Status.UNAVAILABLE for r in resolved):
        ring = theme.line_width * JUNCTION_RING
        attrs: dict[str, svg.AttrValue] = {
            "fill": theme.background,
            "stroke": theme.color(Status.UNAVAILABLE),
            "stroke-width": ring,
        }
        return svg.circle(element.at[0], element.at[1], radius - ring / 2, attrs)
    return svg.circle(element.at[0], element.at[1], radius, {"fill": theme.color(Status.NORMAL)})


#: Extra height a display must have over its page before the annunciator band
#: appears (a row of tiles); anything less is letterboxed as before.
BAND_MIN = TILE_HEIGHT + 16.0


def canvas_height(page: Page, target: Target) -> float:
    """The canvas height to draw ``page`` on for ``target``: the page's own, or, on a
    display proportionally taller (a 4:3 panel for a 5:3 page) by at least
    ``BAND_MIN``, the page's width at the display's proportions."""
    wanted = page.width * target.height_px / target.width_px
    return wanted if wanted - page.height >= BAND_MIN else page.height


def band_box(page: Page, height: float, style: Style = DEFAULT_STYLE) -> Box:
    """Where the band goes on a canvas ``height`` tall: from the page's own bottom
    strip to the canvas's, keeping attention rings clear of both."""
    top = page.height - style.key_height + RING_OUTSET
    return Box(0, top, page.width, height - style.key_height - RING_OUTSET)


def banner_area(
    width: float, height: float, keys: bool, stamped: bool, style: Style = DEFAULT_STYLE
) -> Box:
    """Where the banner goes on a canvas ``width`` x ``height``: the bottom strip,
    between the inner keys when ``keys`` are shown, short of the "as of" stamp
    when ``stamped``."""
    strip = banner_strip(width, height, style.key_height)
    box = banner_box(strip, style.key_width) if keys else strip
    return Box(box.left, box.top, box.right - STAMP_WIDTH, box.bottom) if stamped else box


#: The least room ``check`` expects the banner to have between the inner keys
#: and the "as of" stamp: about 16 characters of message.
MIN_BANNER = 200.0


def strip_overlaps(page: Page, style: Style = DEFAULT_STYLE) -> list[str]:
    """Elements on ``page`` reaching into the bottom strip, where the banner and keys
    cover them, each as a message for ``check``."""
    top = page.height - style.key_height
    out = []
    for e in page.elements:
        if isinstance(e, LineElement):
            bottom = max((y for _, y in e.points), default=None)
        elif isinstance(e, (AlertPanelElement, LogElement)):
            bottom = e.at[1] + e.size[1]
        else:
            box = element_box(e)
            bottom = None if box is None else box.bottom
        if bottom is not None and bottom > top:
            out.append(
                f"{e.id!r} reaches into the bottom strip (below {top:g}), under the banner "
                "and keys: move it up"
            )
    return out


def banner_room(page: Page, keys: bool, stamped: bool, style: Style = DEFAULT_STYLE) -> float:
    """How wide the banner is on ``page`` (see :func:`banner_area`)."""
    box = banner_area(page.width, page.height, keys, stamped, style)
    return box.right - box.left


def _resolver(page: Page, state: StateSnapshot, alerts: AlertView) -> Resolver:
    """A resolver that knows top-level elements' channel values.

    Bindings to another element's channel never chain (the loader forbids
    binding to a channel that is itself such a binding), so one pre-pass over
    top-level elements is enough.
    """
    by_id = {element.id: element for element in page.elements}
    first = Resolver(state, alerts, by_id=by_id)
    values = {}
    for element in page.elements:
        resolved = first.element(element)
        if resolved is not None:
            values[element.id] = resolved.values
    return Resolver(state, alerts, values, by_id)


@dataclass(frozen=True)
class PageStates:
    """What a page shows besides measurements: its symbols' (and containers') states
    in ``glyphs`` and its lines' in ``lines``, each as (id, state) pairs."""

    glyphs: tuple[tuple[str, object], ...]
    lines: tuple[tuple[str, object], ...]


def page_states(page: Page, state: StateSnapshot, alerts: AlertView = NO_ALERTS) -> PageStates:
    """The discrete states of ``page``'s elements: each one's status, its symbol's
    channels that aren't numbers (``open``, ``heating``), and which way a line flows.
    What follows a number, such as a battery's fill or a readout, isn't included."""
    resolver = _resolver(page, state, alerts)
    glyphs: list[tuple[str, object]] = []
    lines: list[tuple[str, object]] = []

    def words(values: Mapping[str, Value], numeric: Collection[str]) -> tuple[object, ...]:
        return tuple(
            None if value.number is not None else value.raw
            for channel, value in values.items()
            if channel not in numeric
        )

    def visit(element: Element) -> None:
        resolved = resolver.element(element)
        if resolved is None or isinstance(element, EnclosureElement):
            return  # an enclosure's status is its members', which are counted themselves
        status, values = resolved.status, resolved.values
        if isinstance(element, LineElement):
            flow = _flow(element, values, resolver)
            lines.append((element.id, (status, flow, words(values, LINE_NUMERIC))))
            return
        found: tuple[object, ...] = ()
        if isinstance(element, SymbolElement):
            found = words(values, symbol_spec(element.type, element.params).numeric)
        glyphs.append((element.id, (status, found)))
        if isinstance(element, GroupElement):
            for item in element.items:
                visit(item)

    for element in page.elements:
        visit(element)
    return PageStates(tuple(glyphs), tuple(lines))


def attention_css(theme: Theme) -> str:
    """CSS for the theme's animated attention cue (flash or pulse); empty otherwise.

    The browser keeps time, so render stays pure. Every attention element shares
    one animation, so they stay in phase.
    """
    attention = theme.attention
    if not attention.animated:
        return ""
    timing = "step-end" if attention.kind is AttentionKind.FLASH else "ease-in-out"
    return (
        f".{ATTENTION_CLASS}{{animation:mfd-attn {svg.fmt(attention.period)}s {timing} infinite}}"
        f"@keyframes mfd-attn{{50%{{opacity:{svg.fmt(attention.low_opacity)}}}}}"
    )


def _layer(element: Element) -> int:
    """Drawing order: frames under the lines (enclosures, by default), then lines and
    symbols, frames over the lines (groups, by default), and nodes last, so junction
    dots sit on top of the lines that meet there."""
    match element:
        case GroupElement() | EnclosureElement():
            return 2 if element.over_lines else 0
        case NodeElement():
            return 3
        case _:
            return 1


def bottom_strip(
    size: tuple[float, float],
    theme: Theme,
    alerts: AlertView,
    shown: Collection[str],
    controls: Controls | None,
    as_of: str | None,
    style: Style,
) -> list[str]:
    """The strip along the bottom of a canvas of ``size``: the stamp, the banner (given
    the systems ``shown`` above it, see ``AlertView.banner``) and the soft keys."""
    width, height = size
    children = []
    box = banner_area(width, height, controls is not None, as_of is not None, style)
    if as_of is not None:
        note = Box(box.right, box.top, box.right + STAMP_WIDTH, box.bottom)
        children.append(svg.element("g", {"id": "as-of"}, [stamp(note, as_of, theme)]))
    named = alerts.banner(shown)
    if named is not None:
        status = SEVERITY_STATUS[alerts.severity(named.alert)]
        message = named.alert.message_at(alerts.severity(named.alert))
        drawn = banner(box, message, named.others, status, theme, named.quiet)
        children.append(svg.element("g", {"id": "banner"}, [drawn]))
    if controls is not None:
        strip = banner_strip(width, height, style.key_height)
        keys = soft_keys(strip, controls, theme, style.key_width)
        children.append(svg.element("g", {"id": "controls"}, [keys]))
    return children


def document(
    children: Sequence[str],
    size: tuple[float, float],
    theme: Theme,
    target: Target,
    names: svg.Attrs,
) -> str:
    """A standalone SVG of ``children`` on a canvas of ``size``, with the attention cue's
    CSS when something uses it. ``names`` are attributes that say what it shows."""
    css = attention_css(theme)
    if css and f'class="{ATTENTION_CLASS}"' in "".join(children):
        children = [svg.element("style", {}, [css]), *children]
    attrs: svg.Attrs = {
        "xmlns": SVG_NS,
        "viewBox": f"0 0 {svg.fmt(size[0])} {svg.fmt(size[1])}",
        "width": target.width_px,
        "height": target.height_px,
        **names,
        "data-theme": theme.name,
    }
    return svg.element("svg", attrs, children) + "\n"


#: Where a page's title is drawn: the center of its text.
TITLE_AT = (80.0, 40.0)


def render_page(
    page: Page,
    state: StateSnapshot,
    theme: Theme,
    target: Target,
    alerts: AlertView = NO_ALERTS,
    controls: Controls | None = None,
    as_of: str | None = None,
    caption: str | None = None,
    style: Style = DEFAULT_STYLE,
) -> str:
    """Render ``page`` with ``state`` for ``target`` as a standalone SVG document.

    ``alerts`` supplies alert definitions, the shared board and its history for
    tiles, alert logs, alert-driven element status and the annunciator banner
    along the bottom of the canvas (see ``AlertView.banner``). ``controls``
    adds the soft keys to that strip, with the banner between them. ``as_of``
    (a short text such as "AS OF 14:05", or two lines split by a newline,
    supplied by the caller) is drawn at the right end of the banner's space,
    which the banner then leaves free. ``caption`` (a demo's narration) is drawn
    in a strip across the top, over the page. ``style`` is the house's layout.

    On a display proportionally taller than the page (see ``canvas_height``),
    the canvas grows to fill it: the page keeps the top, the bottom strip moves
    to the display's bottom, and the band between holds the page's
    ``annunciator`` systems: each one's plate and alert tiles.

    Output is deterministic: no clock, randomness or I/O, and fixed element and
    attribute order.
    """
    logger.debug("rendering page %s for target %s", page.id, target.name)
    height = canvas_height(page, target)
    c = _Ctx(state, theme, alerts, _resolver(page, state, alerts), height - page.height, style)
    ordered = sorted(page.elements, key=_layer)
    layers = [_render_layers(element, c) for element in ordered]
    casings = [casing for casing, _, _ in layers if casing]
    bores = [bore for _, bore, _ in layers if bore]
    frames = sum(_layer(e) == 0 for e in page.elements)
    groups = [group for _, _, group in layers]
    title = _text(
        Placement(*TITLE_AT, "middle", None),
        page.title,
        theme.label_font_size,
        theme.text_color,
        theme,
    )
    children = [
        svg.rect(0, 0, page.width, height, {"fill": theme.background}),
        *([svg.element("g", {"id": "title"}, [title])] if page.title else []),
        *groups[:frames],
        # Every line's casing beneath every bore, and every bore beneath every line's
        # body, so pipes merge at joints with or without a junction dot.
        *([svg.element("g", {"id": "casings"}, casings)] if casings else []),
        *([svg.element("g", {"id": "bores"}, bores)] if bores else []),
        *groups[frames:],
    ]
    shown = [s for e in page.elements if isinstance(e, AlertPanelElement) for s in e.systems]
    if height > page.height and page.annunciator:
        box = band_box(page, height, style)
        drawn, in_band = band(box, page.annunciator, alerts, state, theme, style)
        children.append(svg.element("g", {"id": "annunciator"}, [drawn]))
        shown.extend(in_band)
    size = (page.width, height)
    children += bottom_strip(size, theme, alerts, shown, controls, as_of, style)
    if caption:
        children.append(
            svg.element("g", {"id": "caption"}, [draw_caption(page.width, caption, theme)])
        )
    return document(children, size, theme, target, {"data-page": page.id})
