"""Element geometry: bounding boxes and connection ports."""

from __future__ import annotations

from difflib import get_close_matches

from mfdhome.layout.anchors import OLD_NAMES, Anchor, Box, box_point
from mfdhome.layout.path import Point
from mfdhome.layout.route import Port
from mfdhome.model.page import (
    Element,
    EnclosureElement,
    GroupElement,
    NodeElement,
    SymbolElement,
    TileElement,
)
from mfdhome.symbols.registry import symbol_spec
from mfdhome.symbols.tile import SYSTEM_TILE, tile_box


def element_box(element: Element) -> Box | None:
    """The element's bounding box, or ``None`` for elements without one (lines, text)."""
    match element:
        case SymbolElement():
            return symbol_spec(element.type, element.params).bounds(
                element.at, element.orientation, element.params
            )
        case TileElement():
            return tile_box(*element.at, SYSTEM_TILE)
        case NodeElement():
            return Box.point(*element.at)
        case GroupElement() | EnclosureElement():
            (x, y), (w, h) = element.at, element.size
            return Box(x, y, x + w, y + h)
        case _:
            return None


def port_names(element: Element) -> list[str]:
    """Port names valid on ``element`` (empty for nodes, which connect at their point)."""
    if isinstance(element, (NodeElement, EnclosureElement)) or element_box(element) is None:
        return []
    extra = (
        list(symbol_spec(element.type, element.params).named_ports(element.params))
        if isinstance(element, SymbolElement)
        else []
    )
    edges = [a.value for a in Anchor if a is not Anchor.CENTER]
    return [*extra, *edges]


def _edge(element: Element, port: str, valid: list[str]) -> Anchor:
    """The edge or corner ``port`` names; ``ValueError`` naming the closest port, or
    the new name of one accepted before 0.16."""
    key = port.strip().lower()
    if key in OLD_NAMES:
        raise ValueError(f"port {port!r} is now {OLD_NAMES[key]!r}")
    anchor = Anchor(key) if key in set(Anchor) else Anchor.CENTER
    if anchor is Anchor.CENTER:
        message = f"unknown port {port!r} on {element.id!r}"
        close = get_close_matches(port, valid, n=1, cutoff=0.7)
        if close:
            raise ValueError(f"{message} (did you mean {close[0]!r}?)")
        raise ValueError(f"{message}; expected: {', '.join(valid)}")
    return anchor


def port_key(element: Element, port: str) -> str:
    """``port`` as ``ports`` offsets are keyed: a named port, an edge or a corner.
    Raises ``ValueError`` naming valid ports."""
    if isinstance(element, SymbolElement):
        spec = symbol_spec(element.type, element.params)
        if port in spec.named_ports(element.params):
            return port
    return _edge(element, port, port_names(element)).value


def find_port(element: Element, port: str | None) -> Port:
    """The connection point and outward direction of ``port`` on ``element``.

    Nodes take no port and have no direction. Other boxed elements accept their
    type's named ports and the box's edge midpoints (pointing outward) and
    corners (no direction), each slid along its edge by the element's ``ports``
    offset. Raises ``ValueError`` listing valid ports, or for an offset that
    leaves the edge.
    """
    found = _base_port(element, port)
    offsets = element.ports if isinstance(element, (SymbolElement, GroupElement)) else {}
    if port is None or not offsets:
        return found
    offset = offsets.get(port_key(element, port))
    box = element_box(element)
    return found if offset is None or box is None else _slid(element.id, port, found, box, offset)


def _slid(element_id: str, port: str, found: Port, box: Box, offset: float) -> Port:
    """``found`` moved ``offset`` along its edge (+ is right or down), kept on ``box``."""
    if found.direction is None:
        raise ValueError(
            f"port {port!r} on {element_id!r} has no edge to slide along: "
            "offset an edge or a port with a direction"
        )
    (x, y), across = found.point, found.direction[0] != 0
    low, high = (box.top - y, box.bottom - y) if across else (box.left - x, box.right - x)
    if not low - _EPS <= offset <= high + _EPS:
        raise ValueError(
            f"offset {offset:g} moves port {port!r} off {element_id!r}: use {low:g} to {high:g}"
        )
    return Port((x, y + offset) if across else (x + offset, y), found.direction)


#: Slack for offsets that land exactly on a corner.
_EPS = 1e-9


def _base_port(element: Element, port: str | None) -> Port:
    if isinstance(element, NodeElement):
        if port is not None:
            raise ValueError(f"node {element.id!r} has no ports; connect to {element.id!r}")
        return Port(element.at)
    if isinstance(element, EnclosureElement):
        raise ValueError(
            f"enclosure {element.id!r} has no ports; connect to the elements inside it"
        )
    box = element_box(element)
    if box is None:
        raise ValueError(f"{element.id!r} cannot be connected to")
    valid = port_names(element)
    if port is None:
        raise ValueError(f"connecting to {element.id!r} needs a port: {', '.join(valid)}")
    if isinstance(element, SymbolElement):
        spec = symbol_spec(element.type, element.params)
        named = spec.named_ports(element.params).get(port)
        if named is not None:
            return named(element.at, element.orientation)
    anchor = _edge(element, port, valid)
    x, y = box_point(box, anchor)
    # Edge midpoints sit on the element's own axis, not the box center: a box can
    # be asymmetric (the battery's terminal nub makes its box taller on top).
    cx, cy = element_center(element)
    point = (cx if anchor.column == "center" else x, cy if anchor.row == "center" else y)
    return Port(point, _OUTWARD.get(anchor))


#: Outward directions of edge-midpoint ports; corners have none.
_OUTWARD: dict[Anchor, Point] = {
    Anchor.CENTER_LEFT: (-1.0, 0.0),
    Anchor.CENTER_RIGHT: (1.0, 0.0),
    Anchor.TOP_CENTER: (0.0, -1.0),
    Anchor.BOTTOM_CENTER: (0.0, 1.0),
}


def element_center(element: Element) -> Point:
    """The element's own center point (its ``at`` for symbols, tiles and nodes)."""
    match element:
        case SymbolElement() | TileElement() | NodeElement():
            return element.at
        case GroupElement() | EnclosureElement():
            (x, y), (w, h) = element.at, element.size
            return (x + w / 2, y + h / 2)
        case _:
            raise ValueError(f"{element.id!r} has no center")
