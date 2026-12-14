"""Annunciator tiles, the system plates heading them, the banner, and the "as of"
stamp beside the banner."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from mfdhome.layout.anchors import Box
from mfdhome.model.binding import Status
from mfdhome.symbols import svg
from mfdhome.symbols.style import CHAR_WIDTH, dotted, fit, font, text_at
from mfdhome.themes.theme import AttentionKind, Theme, TileFill

#: Every tile's height (band rows and the displays that fit a band depend on it).
TILE_HEIGHT = 48.0
#: The e-paper attention ring's distance outside a tile; tiles sit at least 14
#: apart, so neighbors' rings stay at least 4 apart.
RING_OUTSET = 5.0
BANNER_HEIGHT = 40.0
BANNER_PAD = 16.0  # between the banner's edges and its text
#: Width of the "as of" stamp at the right end of the banner's space.
STAMP_WIDTH = 130.0
#: The longest label line a tile holds (at 16 units in a monospace font, between
#: its two side columns); a label may have two lines (see ``tile_lines``).
TILE_CHARS = 7
#: Line spacing of a two-line label, relative to the font size.
TILE_LINE_STEP = 1.05
#: Width of the columns down a tile's left side (severity dots) and right side
#: (the CLR mark); the label is centered on the tile between them.
TILE_COLUMN = 19.0
#: Severity dots: diameter, and spacing between centers. Each severity has its
#: slot: advisory at the bottom, caution in the middle, warning at the top.
DOT_SIZE = 7.0
DOT_STEP = 12.0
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
    ``dots`` are the severity slots it shows a dot in (0 advisory, 1 caution,
    2 warning: the severities its alerts can show; empty: none), ``filled``
    fills those below it (the severity shown plus one; 0 while dark).
    """

    status: Status | None
    cleared: bool = False
    attention: bool = False
    unavailable: bool = False
    dots: frozenset[int] = frozenset()
    filled: int = 0


class ClearedMark(StrEnum):
    """Where a cleared tile's CLR goes: rotated in a column down the right side,
    or small in the top-right corner (a two-line label moving down clear of it)."""

    COLUMN = "column"
    CORNER = "corner"


@dataclass(frozen=True)
class TileStyle:
    """How a kind of tile is drawn: its ``width``, whether it shows severity
    ``dots`` (when its look has any) and where its CLR mark goes. Alert tiles in
    the alerts panel and in the band, and system tiles, each have one, so they
    can be styled apart (they match today)."""

    width: float = 108.0
    dots: bool = True
    cleared: ClearedMark = ClearedMark.COLUMN


#: The alert panel's tiles (the alerts page), the band's, and system tiles.
PANEL_TILE = TileStyle()
BAND_TILE = TileStyle()
SYSTEM_TILE = TileStyle(dots=False)
#: How far a cleared two-line label moves down, clear of a corner CLR mark.
CLEARED_DROP = 5.0


def tile_box(x: float, y: float, style: TileStyle = PANEL_TILE) -> Box:
    """Bounding box of a tile in ``style`` centered at (x, y)."""
    half = style.width / 2
    return Box(x - half, y - TILE_HEIGHT / 2, x + half, y + TILE_HEIGHT / 2)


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


def tile_lines(label: str) -> list[str] | None:
    """The lines a tile draws ``label`` on: as given when split by a newline; one
    line while it fits (``TILE_CHARS``); else two, split at the space that leaves
    the longer line shortest. ``None`` when it doesn't fit two lines."""
    if "\n" in label:
        lines = label.split("\n")
    elif len(label) <= TILE_CHARS:
        lines = [label]
    else:
        splits = [[label[:i], label[i + 1 :]] for i, c in enumerate(label) if c == " "]
        lines = min(splits, key=lambda s: max(map(len, s)), default=[label])
    fits = len(lines) <= 2 and all(len(line) <= TILE_CHARS for line in lines)
    return lines if fits else None


def _dots(box: Box, look: TileLook, color: str, theme: Theme) -> list[str]:
    """A dot in the tile's left column for each of ``look.dots``, in its
    severity's slot (advisory bottom, caution middle, warning top), so a lone
    dot reads as its severity by where it sits; those below ``look.filled``
    filled, the rest hollow."""
    cx = box.left + TILE_COLUMN / 2
    bottom = box.cy + DOT_STEP
    ring = theme.symbol_stroke_width * 0.75
    out = []
    for i in sorted(look.dots):
        cy = bottom - i * DOT_STEP
        if i < look.filled:
            out.append(svg.circle(cx, cy, DOT_SIZE / 2, {"fill": color}))
        else:
            attrs: svg.Attrs = {"fill": "none", "stroke": color, "stroke-width": ring}
            out.append(svg.circle(cx, cy, (DOT_SIZE - ring) / 2, attrs))
    return out


def _cleared_mark(box: Box, style: TileStyle, color: str, theme: Theme) -> str:
    small = font(theme, theme.font_size * 0.75, color)
    if style.cleared is ClearedMark.CORNER:
        attrs: svg.Attrs = {
            "x": box.right - 6,
            "y": box.top + 6,
            "text-anchor": "end",
            "dominant-baseline": "hanging",
            **small,
        }
        return svg.element("text", attrs, [CLEARED_MARK])
    cx, cy = box.right - TILE_COLUMN / 2, box.cy
    attrs = {
        "x": cx,
        "y": cy,
        "text-anchor": "middle",
        "dominant-baseline": "middle",
        "transform": f"rotate(-90 {svg.fmt(cx)} {svg.fmt(cy)})",
        **small,
    }
    return svg.element("text", attrs, [CLEARED_MARK])


def tile(
    x: float,
    y: float,
    label: str,
    look: TileLook,
    theme: Theme,
    ack: Sequence[str] = (),
    style: TileStyle = PANEL_TILE,
) -> str:
    """Render an annunciator tile in ``style`` centered at (x, y); its label is at
    the theme's text size, like the soft keys', centered on the tile, up to
    ``TILE_CHARS`` characters on each of its lines (see ``tile_lines``). Severity
    dots fill the left column (dark: in the dim color); a cleared tile's CLR mark
    goes where the style puts it. A tap on it acknowledges the ``ack`` alerts
    (those it stands for)."""
    box = tile_box(x, y, style)
    parts, text_color = panel(box, look, theme, opaque=False, ring=True)
    cleared = look.status is not None and look.cleared
    lines = tile_lines(label) or label.split("\n")
    step = theme.font_size * TILE_LINE_STEP
    drop = CLEARED_DROP if cleared and len(lines) > 1 and style.cleared is ClearedMark.CORNER else 0
    first = y - step * (len(lines) - 1) / 2 + drop
    parts.extend(
        text_at(x, first + i * step, line, theme, theme.font_size, text_color)
        for i, line in enumerate(lines)
    )
    if look.dots and style.dots:
        parts.extend(_dots(box, look, theme.dim if look.status is None else text_color, theme))
    if cleared:
        parts.append(_cleared_mark(box, style, text_color, theme))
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
    size = theme.label_font_size
    text_attrs = {"dominant-baseline": "middle", **font(theme, size, text_color)}
    count = f"+{others}" if others else ""
    # The message ends before the count, with a gap of one pad: cut short if need be.
    room = (
        box.right
        - box.left
        - 2 * BANNER_PAD
        - (len(count) * size * CHAR_WIDTH + BANNER_PAD if count else 0)
    )
    parts.append(
        svg.element(
            "text",
            {"x": box.left + BANNER_PAD, "y": box.cy, "text-anchor": "start", **text_attrs},
            [svg.text(fit(message, room, size))],
        )
    )
    if count:
        parts.append(
            svg.element(
                "text",
                {"x": box.right - BANNER_PAD, "y": box.cy, "text-anchor": "end", **text_attrs},
                [count],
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


#: Height of a caption strip (demo narration) across the top of the canvas.
CAPTION_HEIGHT = 32.0


def caption(width: float, text: str, theme: Theme) -> str:
    """A caption across the top of a ``width``-wide canvas, over the page: the
    theme's background, a rule beneath in its structure color, the text centered."""
    rule = theme.structure or theme.dim
    return "".join(
        [
            svg.rect(0, 0, width, CAPTION_HEIGHT, {"fill": theme.background}),
            svg.line(0, CAPTION_HEIGHT, width, CAPTION_HEIGHT, {"stroke": rule, "stroke-width": 1}),
            text_at(width / 2, CAPTION_HEIGHT / 2, text, theme, theme.font_size, theme.text_color),
        ]
    )
