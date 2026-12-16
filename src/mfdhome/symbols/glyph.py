"""User-defined glyphs: simple shapes from the house's ``defs.yaml``, drawn in the
theme's colors and weights like any built-in symbol.

A glyph's shapes and ports are in its own box (``size``, origin top-left); the
element is centered at its ``at``. Color, weight and the no-data dots come from
the status, never from the glyph.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from mfdhome.layout.anchors import Box
from mfdhome.layout.path import Point
from mfdhome.layout.route import Port
from mfdhome.model.binding import Status
from mfdhome.symbols import svg
from mfdhome.symbols.style import detail, stroke, text_at
from mfdhome.themes.theme import Theme

#: Default text size relative to the theme's font size, as built-in tags.
TEXT_SCALE = 0.75


class Fill(StrEnum):
    """How a shape is filled: never, while the glyph is active, or always."""

    NONE = "none"
    ACTIVE = "active"
    SOLID = "solid"


@dataclass(frozen=True)
class Shape:
    """One shape: ``kind`` (rect, circle, line, path, text) and its numbers in the
    glyph's box (rect x, y, w, h; circle cx, cy, r; line x1, y1, x2, y2; text x, y).
    ``outline`` shapes take the status weight; ``when`` limits a shape to states."""

    kind: str
    at: tuple[float, ...] = ()
    d: str = ""
    text: str = ""
    radius: float = 0.0
    scale: float = TEXT_SCALE
    outline: bool = False
    fill: Fill = Fill.NONE
    when: frozenset[str] | None = None


@dataclass(frozen=True)
class Glyph:
    """A user-defined symbol: its ``size``, the states that make it ``active``,
    extra numeric ``channels``, ports (name, point on the box's edge) and shapes."""

    name: str
    size: Point
    shapes: tuple[Shape, ...]
    active: frozenset[str] = frozenset({"on"})
    channels: tuple[str, ...] = ()
    ports: tuple[tuple[str, Point], ...] = ()


def glyph_box(x: float, y: float, glyph: Glyph) -> Box:
    """The glyph's box centered at (x, y)."""
    w, h = glyph.size
    return Box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def edge_direction(point: Point, size: Point) -> Point | None:
    """The outward direction of a point on one edge of a box of ``size`` at the origin;
    ``None`` off the edges or on a corner."""
    (px, py), (w, h) = point, size
    sides = [
        d
        for d, on in (
            ((-1.0, 0.0), px == 0),
            ((1.0, 0.0), px == w),
            ((0.0, -1.0), py == 0),
            ((0.0, 1.0), py == h),
        )
        if on
    ]
    inside = 0 <= px <= w and 0 <= py <= h
    return sides[0] if inside and len(sides) == 1 else None


def glyph_ports(x: float, y: float, glyph: Glyph) -> dict[str, Port]:
    """The glyph's ports with the element centered at (x, y), pointing out of their edge."""
    w, h = glyph.size
    left, top = x - w / 2, y - h / 2
    out = {}
    for name, (px, py) in glyph.ports:
        direction = edge_direction((px, py), glyph.size)
        out[name] = Port((left + px, top + py), direction)
    return out


def glyph(x: float, y: float, glyph: Glyph, state: str | None, status: Status, theme: Theme) -> str:
    """Draw ``glyph`` centered at (x, y) in ``state`` (lowercased; ``None`` without
    data, which shows only the shapes without ``when``)."""
    w, h = glyph.size
    active = state is not None and state in glyph.active
    parts = [
        _shape(s, active, status, theme)
        for s in glyph.shapes
        if s.when is None or (state is not None and state in s.when)
    ]
    origin = f"translate({svg.fmt(x - w / 2)} {svg.fmt(y - h / 2)})"
    return svg.element("g", {"transform": origin}, parts)


def _shape(shape: Shape, active: bool, status: Status, theme: Theme) -> str:
    if shape.kind == "text":
        x, y = shape.at
        size = theme.font_size * shape.scale
        return text_at(x, y, shape.text, theme, size, theme.text_in(status))
    width = theme.symbol_stroke_width
    lines = stroke(status, theme, width) if shape.outline else detail(status, theme, width)
    filled = shape.fill is Fill.SOLID or (shape.fill is Fill.ACTIVE and active)
    attrs: svg.Attrs = {
        "fill": theme.color(status) if filled else "none",
        "stroke-linejoin": "round",
        "stroke-linecap": "round",
        **lines,
    }
    match shape.kind:
        case "rect":
            x, y, rw, rh = shape.at
            return svg.rect(x, y, rw, rh, {"rx": shape.radius, **attrs} if shape.radius else attrs)
        case "circle":
            cx, cy, r = shape.at
            return svg.circle(cx, cy, r, attrs)
        case "line":
            x1, y1, x2, y2 = shape.at
            return svg.line(x1, y1, x2, y2, attrs)
        case _:
            return svg.element("path", {"d": shape.d, **attrs})
