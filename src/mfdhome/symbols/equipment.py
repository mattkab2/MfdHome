"""House equipment: a standby generator, an EV charger, a humidifier and a generic
appliance.

Each is an outline with one inner glyph, filled while the equipment works: a
generator is a circle with a sine wave (the AC source mark), an EV charger an
upright box with a plug, cabled while a car is plugged in, a humidifier a box
with a water drop (its water panel's life a readout, like a filter's), and an
appliance a box with a control strip and a short code (``WSH``, ``DRY``,
``DW``), filled as a whole while it runs.
"""

from __future__ import annotations

from mfdhome.layout.anchors import Box
from mfdhome.layout.route import Port
from mfdhome.model.binding import Status
from mfdhome.symbols import svg
from mfdhome.symbols.style import detail, glyph, ink, stroke, text_at
from mfdhome.symbols.svg import AttrValue
from mfdhome.themes.theme import Theme

GENERATOR_RADIUS = 20.0
WAVE_HALF = 10.0  # the sine wave's half width; it rises and falls by the same
CHARGER_WIDTH = 40.0
CHARGER_HEIGHT = 56.0
PLUG_WIDTH = 18.0
PLUG_HEIGHT = 14.0
PRONG = 7.0  # prong length, above the plug
PRONG_INSET = 4.0  # from the center line
HUMIDIFIER_SIZE = 40.0
DROP_RADIUS = 8.0  # the drop's bulb; its tip stands 2 radii above the bulb's center
APPLIANCE_WIDTH = 48.0
APPLIANCE_HEIGHT = 40.0
STRIP = 12.0  # the control strip, below the top edge
CODE_SCALE = 0.75
CORNER = 4.0


def _box(x: float, y: float, width: float, height: float) -> Box:
    return Box(x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def _frame(box: Box, attrs: dict[str, AttrValue]) -> str:
    return svg.rect(
        box.left,
        box.top,
        box.right - box.left,
        box.bottom - box.top,
        {"rx": CORNER, **attrs},
    )


def _outline(status: Status, theme: Theme) -> dict[str, AttrValue]:
    return {"fill": "none", **stroke(status, theme, theme.symbol_stroke_width)}


def _mark(on_fill: bool, status: Status, theme: Theme) -> dict[str, AttrValue]:
    """A fine mark: in the filled-text color where it crosses a filled glyph."""
    attrs: dict[str, AttrValue] = {
        "fill": "none",
        "stroke-linecap": "round",
        **detail(status, theme, theme.symbol_stroke_width),
    }
    if on_fill:
        attrs["stroke"] = ink(True, status, theme)
    return attrs


def generator_box(x: float, y: float) -> Box:
    """Bounding box of a generator centered at (x, y)."""
    return _box(x, y, 2 * GENERATOR_RADIUS, 2 * GENERATOR_RADIUS)


def generator(x: float, y: float, running: bool, status: Status, theme: Theme) -> str:
    """Render a generator centered at (x, y): a circle with a sine wave, filled while
    ``running``."""
    f, h = svg.fmt, WAVE_HALF
    wave = f"M{f(x - h)} {f(y)} Q{f(x - h / 2)} {f(y - h)} {f(x)} {f(y)} T{f(x + h)} {f(y)}"
    return svg.circle(x, y, GENERATOR_RADIUS, glyph(running, status, theme)) + svg.element(
        "path", {"d": wave, **_mark(running, status, theme)}
    )


def charger_box(x: float, y: float) -> Box:
    """Bounding box of an EV charger centered at (x, y)."""
    return _box(x, y, CHARGER_WIDTH, CHARGER_HEIGHT)


def charger_ports(x: float, y: float) -> dict[str, Port]:
    """The supply: ``in`` on top."""
    return {"in": Port((x, y - CHARGER_HEIGHT / 2), (0.0, -1.0))}


def ev_charger(
    x: float, y: float, plugged: bool, charging: bool, status: Status, theme: Theme
) -> str:
    """Render an EV charger centered at (x, y): an upright box with a plug, a cable
    down from the plug while ``plugged`` and the plug filled while ``charging``."""
    top = y - PLUG_HEIGHT / 2
    parts = [
        _frame(charger_box(x, y), _outline(status, theme)),
        svg.rect(
            x - PLUG_WIDTH / 2,
            top,
            PLUG_WIDTH,
            PLUG_HEIGHT,
            {"rx": 3, **glyph(charging, status, theme)},
        ),
        *(
            svg.line(x + dx, top, x + dx, top - PRONG, _mark(False, status, theme))
            for dx in (-PRONG_INSET, PRONG_INSET)
        ),
    ]
    if plugged:
        bottom = y + CHARGER_HEIGHT / 2
        parts.append(svg.line(x, top + PLUG_HEIGHT, x, bottom, _mark(False, status, theme)))
    return "".join(parts)


def humidifier_box(x: float, y: float) -> Box:
    """Bounding box of a humidifier centered at (x, y)."""
    return _box(x, y, HUMIDIFIER_SIZE, HUMIDIFIER_SIZE)


def humidifier_ports(x: float, y: float) -> dict[str, Port]:
    """Air in on the left and out on the right (swapped, mirrored), inline in a duct
    or beside one through either; its water supply (``water``) underneath."""
    half = HUMIDIFIER_SIZE / 2
    return {
        "in": Port((x - half, y), (-1.0, 0.0)),
        "out": Port((x + half, y), (1.0, 0.0)),
        "water": Port((x, y + half), (0.0, 1.0)),
    }


def humidifier(x: float, y: float, humidifying: bool, status: Status, theme: Theme) -> str:
    """Render a humidifier centered at (x, y): a box with a water drop, filled while
    ``humidifying``."""
    f, r = svg.fmt, DROP_RADIUS
    cy = y + r / 2  # the bulb's center: the drop sits centered in the box
    tip = cy - 2 * r
    drop = (
        f"M{f(x)} {f(tip)}"
        f" C{f(x + r * 0.4)} {f(tip + r * 0.8)} {f(x + r)} {f(cy - r * 0.6)} {f(x + r)} {f(cy)}"
        f" A{f(r)} {f(r)} 0 0 1 {f(x - r)} {f(cy)}"
        f" C{f(x - r)} {f(cy - r * 0.6)} {f(x - r * 0.4)} {f(tip + r * 0.8)} {f(x)} {f(tip)} Z"
    )
    return _frame(humidifier_box(x, y), _outline(status, theme)) + svg.element(
        "path", {"d": drop, **glyph(humidifying, status, theme)}
    )


def appliance_box(x: float, y: float) -> Box:
    """Bounding box of an appliance centered at (x, y)."""
    return _box(x, y, APPLIANCE_WIDTH, APPLIANCE_HEIGHT)


def appliance(x: float, y: float, code: str, running: bool, status: Status, theme: Theme) -> str:
    """Render an appliance centered at (x, y): a box with a control strip across its
    top and ``code`` below, filled while ``running``."""
    box = appliance_box(x, y)
    strip = box.top + STRIP
    parts = [
        _frame(box, glyph(running, status, theme)),
        svg.line(box.left, strip, box.right, strip, _mark(running, status, theme)),
    ]
    if code:
        size = theme.font_size * CODE_SCALE
        parts.append(
            text_at(x, (strip + box.bottom) / 2, code, theme, size, ink(running, status, theme))
        )
    return "".join(parts)
