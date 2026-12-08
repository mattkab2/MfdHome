"""Point sensor symbols: an on/off ``sensor``, a numeric ``gauge`` and a ``radon``
readout.

A sensor (leak, smoke, CO, gas, motion, ...) is a small diamond, never a
circle, so it can't be mistaken for a meter, with a 1 to 3 letter code inside.
It is drawn filled while tripped. A gauge is a small box showing a reading
(a room temperature, a pressure), colored by its status. A radon readout is a
square holding the radiation trefoil with a box for the reading on its right.
"""

from __future__ import annotations

import math

from mfdhome.layout.anchors import Box
from mfdhome.model.binding import Status
from mfdhome.symbols import svg
from mfdhome.symbols.style import glyph, ink, stroke, text_at
from mfdhome.symbols.svg import AttrValue
from mfdhome.themes.theme import Theme

SENSOR_HALF = 14.0  # half the diamond's diagonal
CODE_SCALE = 0.6  # code size relative to the theme's font size
GAUGE_WIDTH = 64.0
GAUGE_HEIGHT = 24.0
READING_SCALE = 0.75
RADON_HEIGHT = 32.0  # the trefoil's square is RADON_HEIGHT wide
RADON_READING_WIDTH = 88.0
RADON_WIDTH = RADON_HEIGHT + RADON_READING_WIDTH
TREFOIL_OUTER = 12.0
TREFOIL_INNER = 4.5
TREFOIL_HUB = 2.5


def sensor_box(x: float, y: float) -> Box:
    """Bounding box of a sensor centered at (x, y)."""
    return Box(x - SENSOR_HALF, y - SENSOR_HALF, x + SENSOR_HALF, y + SENSOR_HALF)


def gauge_box(x: float, y: float) -> Box:
    """Bounding box of a gauge centered at (x, y)."""
    return Box(x - GAUGE_WIDTH / 2, y - GAUGE_HEIGHT / 2, x + GAUGE_WIDTH / 2, y + GAUGE_HEIGHT / 2)


def _centered(x: float, y: float, text: str, size: float, color: str, theme: Theme) -> str:
    return text_at(x, y, text, theme, size, color)


def sensor(x: float, y: float, code: str, tripped: bool, status: Status, theme: Theme) -> str:
    """Render a sensor centered at (x, y): a diamond, filled while ``tripped``."""
    h = SENSOR_HALF
    diamond = svg.polygon(
        ((x, y - h), (x + h, y), (x, y + h), (x - h, y)), glyph(tripped, status, theme)
    )
    if not code:
        return diamond
    return diamond + _centered(
        x, y, code, theme.font_size * CODE_SCALE, ink(tripped, status, theme), theme
    )


def gauge(x: float, y: float, reading: str, status: Status, theme: Theme) -> str:
    """Render a gauge centered at (x, y): a box with ``reading`` inside."""
    box = gauge_box(x, y)
    frame = svg.rect(
        box.left,
        box.top,
        GAUGE_WIDTH,
        GAUGE_HEIGHT,
        {"rx": 3, "fill": "none", **stroke(status, theme, theme.symbol_stroke_width)},
    )
    text = _centered(x, y, reading, theme.font_size * READING_SCALE, theme.text_in(status), theme)
    return frame + text


def radon_box(x: float, y: float) -> Box:
    """Bounding box of a radon readout centered at (x, y)."""
    return Box(x - RADON_WIDTH / 2, y - RADON_HEIGHT / 2, x + RADON_WIDTH / 2, y + RADON_HEIGHT / 2)


def _blade(cx: float, cy: float, toward: float) -> str:
    """Path data for one trefoil blade: a 60-degree ring sector centered on ``toward``
    (degrees, clockwise from +x as on screen)."""

    def at(radius: float, degrees: float) -> str:
        a = math.radians(degrees)
        return f"{svg.fmt(cx + radius * math.cos(a))} {svg.fmt(cy + radius * math.sin(a))}"

    start, end = toward - 30, toward + 30
    outer, inner = svg.fmt(TREFOIL_OUTER), svg.fmt(TREFOIL_INNER)
    return (
        f"M{at(TREFOIL_INNER, start)} L{at(TREFOIL_OUTER, start)} "
        f"A{outer} {outer} 0 0 1 {at(TREFOIL_OUTER, end)} L{at(TREFOIL_INNER, end)} "
        f"A{inner} {inner} 0 0 0 {at(TREFOIL_INNER, start)} Z"
    )


def radon(x: float, y: float, reading: str, status: Status, theme: Theme) -> str:
    """Render a radon readout centered at (x, y): the trefoil in a square, the
    reading in the box to its right. The outline carries the status weight and,
    with no data, the dots; the trefoil is filled in the status color."""
    box = radon_box(x, y)
    divider = box.left + RADON_HEIGHT
    outline = stroke(status, theme, theme.symbol_stroke_width)
    frame = svg.rect(
        box.left, box.top, RADON_WIDTH, RADON_HEIGHT, {"rx": 3, "fill": "none", **outline}
    ) + svg.line(divider, box.top, divider, box.bottom, outline)
    cx, cy = box.left + RADON_HEIGHT / 2, y
    marks: dict[str, AttrValue] = {"fill": theme.color(status)}  # an emblem: too small for dots
    # One blade points down and two up, as on the warning sign.
    trefoil = "".join(
        svg.element("path", {"d": _blade(cx, cy, toward), **marks}) for toward in (90, 210, 330)
    ) + svg.circle(cx, cy, TREFOIL_HUB, marks)
    text = _centered(
        (divider + box.right) / 2,
        y,
        reading,
        theme.font_size * READING_SCALE,
        theme.text_in(status),
        theme,
    )
    return frame + trefoil + text
