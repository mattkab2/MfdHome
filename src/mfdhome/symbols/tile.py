"""Annunciator tiles, the system plates heading them, the banner, and the "as of"
stamp beside the banner."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from mfdhome.layout.anchors import Box
from mfdhome.model.binding import Status
from mfdhome.symbols import svg
from mfdhome.symbols.style import dotted, font, text_at
from mfdhome.themes.theme import AttentionKind, Theme, TileFill

TILE_WIDTH = 96.0
TILE_HEIGHT = 48.0
#: The e-paper attention ring's distance outside a tile; tiles sit at least 14
#: apart, so neighbors' rings stay at least 4 apart.
RING_OUTSET = 5.0
BANNER_HEIGHT = 40.0
#: Width of the "as of" stamp at the right end of the banner's space.
STAMP_WIDTH = 130.0
#: The longest label line a tile holds (at 16 units in a monospace font); a label
#: may have two lines (a parameterized alert's short over its instance's).
TILE_CHARS = 8
#: Line spacing of a two-line label, relative to the font size.
TILE_LINE_STEP = 1.05
#: How far a cleared two-line label moves down, clear of the CLR mark.
CLEARED_DROP = 5.0
#: A system plate is a soft key's size, its corners cut by ``PLATE_CHAMFER``.
PLATE_WIDTH = 100.0
PLATE_HEIGHT = 40.0
PLATE_CHAMFER = 10.0
CLEARED_MARK = "CLR"
ATTENTION_CLASS = "attn"


@dataclass(frozen=True)
class TileLook:
    """Resolved tile state.

    ``status`` is the lit color role, or ``None`` for a dark tile. ``cleared``
    means latched but no longer active. ``attention`` means unacknowledged.
    """

    status: Status | None
    cleared: bool = False
    attention: bool = False
    unavailable: bool = False


def tile_box(x: float, y: float) -> Box:
    """Bounding box of a tile centered at (x, y)."""
    return Box(x - TILE_WIDTH / 2, y - TILE_HEIGHT / 2, x + TILE_WIDTH / 2, y + TILE_HEIGHT / 2)


def attention_group(
    parts: list[str], attention: bool, theme: Theme, ack: Sequence[str] = ()
) -> str:
    """Group ``parts``, animated with the theme's attention cue when ``attention`` is set.

    ``ack`` names the alerts a tap acknowledges (``data-ack``, space-separated).
    """
    animated = attention and theme.attention.animated
    attrs: svg.Attrs = {
        "class": ATTENTION_CLASS if animated else None,
        "data-ack": " ".join(ack) or None,
    }
    return svg.element("g", attrs, parts)


def _ring(box: Box, color: str, theme: Theme) -> str:
    return svg.rect(
        box.left - RING_OUTSET,
        box.top - RING_OUTSET,
        box.right - box.left + 2 * RING_OUTSET,
        box.bottom - box.top + 2 * RING_OUTSET,
        {"fill": "none", "stroke": color, "stroke-width": theme.symbol_stroke_width},
    )


def panel(
    box: Box, look: TileLook, theme: Theme, opaque: bool, ring: bool
) -> tuple[list[str], str]:
    """The tile/banner rectangle(s) and the color for text drawn on it.

    ``ring`` allows the static attention ring (on themes that use one).
    """
    rect: dict[str, svg.AttrValue] = {
        "x": box.left,
        "y": box.top,
        "width": box.right - box.left,
        "height": box.bottom - box.top,
    }
    background = theme.background if opaque else "none"
    if look.status is None:
        color = theme.color(Status.UNAVAILABLE)
        attrs = {
            **rect,
            "fill": background,
            "stroke": color if look.unavailable else theme.dim,
            "stroke-width": theme.symbol_stroke_width,
            **(dotted(theme) if look.unavailable else {}),
        }
        return [svg.element("rect", attrs)], color

    color = theme.color(look.status)
    width = theme.symbol_stroke_width * theme.weight(look.status)
    fill = theme.tile_fill.get(look.status, TileFill.OUTLINE)
    parts = []
    if fill is TileFill.FILLED and not look.cleared:
        parts.append(
            svg.element("rect", {**rect, "fill": color, "stroke": color, "stroke-width": width})
        )
        text_color = theme.filled_text.get(look.status, theme.background)
    else:
        parts.append(
            svg.element(
                "rect", {**rect, "fill": background, "stroke": color, "stroke-width": width}
            )
        )
        text_color = theme.text_in(look.status)
    if ring and look.attention and theme.attention.kind is AttentionKind.RING:
        parts.append(_ring(box, color, theme))
    return parts, text_color


def tile(
    x: float, y: float, label: str, look: TileLook, theme: Theme, ack: Sequence[str] = ()
) -> str:
    """Render an annunciator tile centered at (x, y); its label is at the theme's
    text size, like the soft keys', so up to ``TILE_CHARS`` characters fit on each of
    its lines (one, or two split by a newline). A tap on it acknowledges the ``ack``
    alerts (those it stands for)."""
    box = tile_box(x, y)
    parts, text_color = panel(box, look, theme, opaque=False, ring=True)
    cleared = look.status is not None and look.cleared
    lines = label.split("\n")
    step = theme.font_size * TILE_LINE_STEP
    first = y - step * (len(lines) - 1) / 2 + (CLEARED_DROP if cleared and len(lines) > 1 else 0)
    parts.extend(
        text_at(x, first + i * step, line, theme, theme.font_size, text_color)
        for i, line in enumerate(lines)
    )
    if cleared:
        parts.append(
            svg.element(
                "text",
                {
                    "x": box.right - 6,
                    "y": box.top + 6,
                    "text-anchor": "end",
                    "dominant-baseline": "hanging",
                    **font(theme, theme.font_size * 0.75, text_color),
                },
                [CLEARED_MARK],
            )
        )
    return attention_group(parts, look.attention, theme, ack)


def plate(x: float, y: float, label: str, theme: Theme) -> str:
    """A system plate centered at (x, y): the system's name, in the background color on
    a chamfered plate. Plates carry no status (their tiles do); they head and group."""
    left, top = x - PLATE_WIDTH / 2, y - PLATE_HEIGHT / 2
    right, bottom, c = left + PLATE_WIDTH, top + PLATE_HEIGHT, PLATE_CHAMFER
    corners = [
        (left + c, top), (right - c, top), (right, top + c), (right, bottom - c),
        (right - c, bottom), (left + c, bottom), (left, bottom - c), (left, top + c),
    ]  # fmt: skip
    shape = svg.polygon(corners, {"fill": theme.plate_color})
    return shape + text_at(x, y, label, theme, theme.label_font_size, theme.background)


def banner_strip(width: float, height: float) -> Box:
    """The strip along the bottom of a canvas reserved for the banner (and soft keys)."""
    return Box(0, height - BANNER_HEIGHT, width, height)


def banner(
    box: Box, message: str, others: int, status: Status, theme: Theme, quiet: bool = False
) -> str:
    """Render the annunciator banner filling ``box`` (normally the bottom strip).

    The banner is opaque, so it reads cleanly over page content. It carries the
    attention cue, unless ``quiet`` (naming an acknowledged alert): then it is
    outlined, like a cleared tile, and steady.
    """
    look = TileLook(status, cleared=quiet, attention=not quiet)
    # No ring: it would fall off the canvas, and the banner itself is the cue.
    parts, text_color = panel(box, look, theme, opaque=True, ring=False)
    text_attrs = {"dominant-baseline": "middle", **font(theme, theme.label_font_size, text_color)}
    parts.append(
        svg.element(
            "text",
            {"x": box.left + 16, "y": box.cy, "text-anchor": "start", **text_attrs},
            [svg.text(message)],
        )
    )
    if others:
        parts.append(
            svg.element(
                "text",
                {"x": box.right - 16, "y": box.cy, "text-anchor": "end", **text_attrs},
                [f"+{others}"],
            )
        )
    return attention_group(parts, look.attention, theme)


#: Size of each line of a two-line stamp, relative to the theme's font size.
STAMP_LINES_SCALE = 0.8


def stamp(box: Box, text: str, theme: Theme) -> str:
    """Render a short note (such as "AS OF 14:05") centered in ``box``, on the background.

    A newline splits it into two smaller lines ("AVG 5M" over "AS OF 14:05").
    """
    lines = text.split("\n")
    size = theme.font_size * (STAMP_LINES_SCALE if len(lines) > 1 else 1.0)
    step = size * 1.15
    first = box.cy - step * (len(lines) - 1) / 2
    return "".join(
        text_at(box.cx, first + i * step, line, theme, size, theme.text_color)
        for i, line in enumerate(lines)
    )
