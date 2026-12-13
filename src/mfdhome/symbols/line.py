"""Line symbol: a polyline, cased (hollow pipe), plain or wavy (radio), with
optional flow arrows (one per direction on a two-way line).

Line severity is carried by pattern as well as color, so it survives palettes
without color: solid = normal/active (solid core while flowing), dashed core =
caution, hatched = warning, dotted = unavailable. Widths come from the theme
alone; the theme's per-status weights apply to symbols, not lines.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise

from mfdhome.layout.path import Point, point_along
from mfdhome.model.binding import Status
from mfdhome.model.page import LineDraw
from mfdhome.symbols import svg
from mfdhome.symbols.style import CHAR_WIDTH, dotted, stroke, text_at
from mfdhome.themes.theme import Theme

#: The flow arrow's proportions, as multiples of the line's drawn width (at
#: least ``ARROW_MIN_WIDTH``): gap from the line's edge, overall length, head
#: length, head depth and shaft thickness.
ARROW_MIN_WIDTH = 8.0
ARROW_GAP = 0.4
ARROW_LENGTH = 3.0
ARROW_HEAD = 1.4
ARROW_DEPTH = 0.8
ARROW_SHAFT = 0.2
#: Inner (hollow) width never drops below this, so a cased line stays visibly hollow.
MIN_HOLLOW = 1.0
#: Caution dashes, as multiples of the drawn width: dash, gap. A plain line's
#: dashes are longer, since a thin dash barely longer than it is wide reads as
#: the no-data dots on a 1-bit panel.
CAUTION_DASH = (1.5, 1.0)
PLAIN_CAUTION_DASH = (4.0, 2.0)
#: Hatch stripes cross the line at this angle to its direction.
HATCH_ANGLE = 45.0
#: An unavailable cased line's wall dots: square, as wide as the wall, about
#: this many wall widths apart (fitted so every corner and end gets one).
WALL_DOT_PERIOD = 3.0
#: A wavy line's sine wave, in canvas units (the same on every theme):
#: wavelength, amplitude, the straight lead at each end, and points per
#: half-wave. Gentle enough that a hollow pipe along it (a wavy line in
#: warning) never folds over itself at the crests.
WAVE_LENGTH = 32.0
WAVE_AMPLITUDE = 4.0
WAVE_LEAD = 6.0
WAVE_STEPS = 12


class Flow(StrEnum):
    """Flow direction relative to the line's point order."""

    FORWARD = "forward"
    REVERSE = "reverse"


@dataclass(frozen=True)
class LineParts:
    """A rendered line, split into layers.

    ``casing`` (the outer strokes of cased lines) is drawn beneath every
    line's ``bore`` (the hollow, or a warning's hatching), and every bore
    beneath every line's ``body`` (core, plain stroke, arrows), so pipes merge
    cleanly where they meet: no wall end crosses an open bore, and no blank
    bore cuts into a flowing core. ``half_width`` is half the drawn width, for
    placing labels clear of it.
    """

    casing: str
    bore: str
    body: str
    half_width: float


def _polyline(pts: Sequence[Point], attrs: dict[str, svg.AttrValue]) -> str:
    return svg.polyline(pts, {"fill": "none", **attrs, "stroke-linejoin": "round"})


def _wave_runs(pts: Sequence[Point]) -> list[list[Point]]:
    """A wavy line's drawn points, one run per segment of ``pts``.

    Each segment holds a whole number of half-waves (stretched to fit), so the
    wave crosses the route at every bend; the line's two ends run straight for
    ``WAVE_LEAD`` into their ports. A segment too short for a half-wave stays
    straight.
    """
    segments = list(pairwise(pts))
    runs = []
    for i, ((ax, ay), (bx, by)) in enumerate(segments):
        length = math.dist((ax, ay), (bx, by))
        start = WAVE_LEAD if i == 0 else 0.0
        end = length - (WAVE_LEAD if i == len(segments) - 1 else 0.0)
        halves = round((end - start) / (WAVE_LENGTH / 2)) if end > start else 0
        if halves < 1:
            runs.append([(ax, ay), (bx, by)])
            continue
        dx, dy = (bx - ax) / length, (by - ay) / length
        steps = halves * WAVE_STEPS
        run = [(ax, ay)] if start > 0 else []
        for k in range(steps + 1):
            u = start + (end - start) * k / steps
            v = WAVE_AMPLITUDE * math.sin(math.pi * k / WAVE_STEPS)
            run.append((ax + dx * u - dy * v, ay + dy * u + dx * v))
        run[-1] = (ax + dx * end, ay + dy * end)  # exactly on the route, not ~1e-15 off
        if end < length:
            run.append((bx, by))
        runs.append(run)
    return runs


def _arrow_spot(
    pts: Sequence[Point], at: float | None, length: float, margin: float
) -> tuple[Point, Point]:
    """Where the flow arrow goes: its center and the segment's direction (in point order).

    At fraction ``at`` of the line's length if given, slid along that segment
    so the arrow (``length`` long, kept ``margin`` from either end) never
    wraps a bend; otherwise, or if that segment is too short, the middle of
    the longest segment.
    """
    segments = [(a, b) for a, b in pairwise(pts) if math.dist(a, b) > 0]
    if at is not None:
        (px, py), _ = point_along(pts, at)
        for (ax, ay), (bx, by) in segments:
            seg = math.dist((ax, ay), (bx, by))
            dx, dy = (bx - ax) / seg, (by - ay) / seg
            u = (px - ax) * dx + (py - ay) * dy
            on_segment = abs((px - ax) * dy - (py - ay) * dx) < 1e-6 and -1e-6 <= u <= seg + 1e-6
            room = length / 2 + margin
            if on_segment and seg >= 2 * room:
                u = min(max(u, room), seg - room)
                return (ax + dx * u, ay + dy * u), (dx, dy)
    a, b = max(segments, key=lambda s: math.dist(*s), default=(pts[0], pts[-1]))
    return point_along((a, b), 0.5)


def arrow_center(pts: Sequence[Point], at: float | None, half: float) -> Point:
    """The center, on the line, of the flow arrow beside a line ``2 * half`` wide
    placed at ``at`` (see ``_arrow_spot``)."""
    width = max(2 * half, ARROW_MIN_WIDTH)
    return _arrow_spot(pts, at, width * ARROW_LENGTH, half + width * ARROW_GAP)[0]


def _arrow(
    pts: Sequence[Point],
    flow: Flow,
    half: float,
    color: str,
    at: float | None,
    avoid: Point | None,
    opposite: bool = False,
) -> str:
    """A harpoon beside the line: a shaft parallel to it, set off from its edge,
    with a half-arrowhead at the downstream end flaring away from the line.

    It sits on the side away from ``avoid`` (the direction of the line's
    labels; by default above horizontal lines and right of vertical ones),
    so it never covers the line's core or its labels; ``opposite`` puts it on
    the other side (a two-way line's backward harpoon).
    """
    width = max(2 * half, ARROW_MIN_WIDTH)
    length = width * ARROW_LENGTH
    (cx, cy), (dx, dy) = _arrow_spot(pts, at, length, half + width * ARROW_GAP)
    nx, ny = -dy, dx
    default = (0.0, -1.0) if abs(dx) >= abs(dy) else (1.0, 0.0)
    ax, ay = avoid if avoid is not None and abs(nx * avoid[0] + ny * avoid[1]) > 1e-9 else default
    if (nx * ax + ny * ay > 0) != opposite:
        nx, ny = -nx, -ny
    if flow is Flow.REVERSE:
        dx, dy = -dx, -dy

    def at_(u: float, v: float) -> Point:
        return (cx + dx * u + nx * v, cy + dy * u + ny * v)

    inner = half + width * ARROW_GAP
    head, depth = width * ARROW_HEAD, width * ARROW_DEPTH
    shaft = max(1.0, width * ARROW_SHAFT)
    tail, tip = at_(-length / 2, inner + shaft / 2), at_(length / 2 - head, inner + shaft / 2)
    return svg.line(
        tail[0], tail[1], tip[0], tip[1], {"stroke": color, "stroke-width": shaft}
    ) + svg.polygon(
        (
            at_(length / 2, inner),
            at_(length / 2 - head, inner),
            at_(length / 2 - head, inner + depth),
        ),
        {"fill": color},
    )


#: Service tag plate: text size relative to the theme's font, padding, height.
TAG_SCALE = 0.75
TAG_PAD = 4.0
TAG_HEIGHT = 16.0


def tag_plate(at: Point, text: str, status: Status, theme: Theme) -> str:
    """A small plate centered on the line at ``at`` naming what it carries (``HW``)."""
    size = theme.font_size * TAG_SCALE
    width = len(text) * size * CHAR_WIDTH + 2 * TAG_PAD
    x, y = at
    plate = svg.rect(
        x - width / 2,
        y - TAG_HEIGHT / 2,
        width,
        TAG_HEIGHT,
        {"rx": 2, "fill": theme.background, **stroke(status, theme, theme.symbol_stroke_width)},
    )
    label = text_at(x, y, text, theme, size, theme.text_in(status))
    return plate + label


def _pattern(status: Status, theme: Theme, width: float) -> dict[str, svg.AttrValue]:
    """Dash attributes for a stroke ``width`` wide in ``status``."""
    if status is Status.UNAVAILABLE:
        # Dots as wide as the stroke, spaced so they stay distinct.
        return {**dotted(theme), "stroke-dasharray": f"0 {svg.fmt(2 * width)}"}
    if status is Status.CAUTION:
        dash, gap = (width * k for k in PLAIN_CAUTION_DASH)
        return {"stroke-dasharray": f"{svg.fmt(dash)} {svg.fmt(gap)}"}
    return {}


def _reach(pts: Sequence[Point], ends: tuple[bool, bool], by: float) -> list[Point]:
    """``pts`` with the ends flagged in ``ends`` (first, last) carried ``by`` further
    along their segment, like a square cap there only."""
    out = list(pts)
    for flagged, end, inner in ((ends[0], 0, 1), (ends[1], -1, -2)):
        (ex, ey), (ix, iy) = out[end], out[inner]
        length = math.dist((ex, ey), (ix, iy))
        if flagged and length > 0:
            out[end] = (ex + (ex - ix) / length * by, ey + (ey - iy) / length * by)
    return out


def _offset(pts: Sequence[Point], distance: float) -> list[Point]:
    """``pts`` moved ``distance`` to the left of their direction, mitered at bends."""
    pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
    normals = []
    for (ax, ay), (bx, by) in pairwise(pts):
        length = math.dist((ax, ay), (bx, by))
        normals.append((-(by - ay) / length, (bx - ax) / length))
    out = []
    for i, (x, y) in enumerate(pts):
        before, after = normals[max(i - 1, 0)], normals[min(i, len(normals) - 1)]
        mx, my = before[0] + after[0], before[1] + after[1]
        norm = math.hypot(mx, my)
        if norm < 1e-9:  # the route doubles back: no miter
            mx, my, scale = after[0], after[1], distance
        else:
            mx, my = mx / norm, my / norm
            scale = distance / (mx * after[0] + my * after[1])
        out.append((x + mx * scale, y + my * scale))
    return out


def _dotted_walls(pts: Sequence[Point], outer: float, wall: float, color: str) -> str:
    """An unavailable cased line's walls: two rows of square dots where its walls
    would be, one dot on every corner and end, so pipes stay recognizable as
    pipes (and meet cleanly at joints) without the round dots' half-circles."""
    parts = []
    for side in ((outer - wall) / 2, -(outer - wall) / 2):
        for a, b in pairwise(_offset(pts, side)):
            length = math.dist(a, b)
            steps = max(1, round(length / (WALL_DOT_PERIOD * wall)))
            step = math.floor(length / steps * 100) / 100  # never past the end
            attrs: dict[str, svg.AttrValue] = {
                "stroke": color,
                "stroke-width": wall,
                "stroke-dasharray": f"0 {svg.fmt(step)}",
                "stroke-linecap": "square",
            }
            parts.append(svg.line(a[0], a[1], b[0], b[1], attrs))
    return "".join(parts)


def _hatch(
    line_id: str, runs: Sequence[Sequence[Point]], width: float, color: str, theme: Theme
) -> list[str]:
    """Fill a hollow ``width`` wide with stripes, one pattern per run (segment).

    Each run's stripes are rotated relative to its segment, so they always
    cross the line (a single page-fixed pattern vanishes on lines at its angle).
    A run is its segment's two ends, or more points along a wave.
    """
    spacing = theme.hatch_spacing
    parts = []
    for i, run in enumerate(runs):
        (ax, ay), (bx, by) = run[0], run[-1]
        if (ax, ay) == (bx, by):
            continue
        angle = math.degrees(math.atan2(by - ay, bx - ax)) + HATCH_ANGLE
        pattern_id = f"hatch-{line_id}-{i}"
        stripe = svg.rect(0, 0, spacing / 2, spacing, {"fill": color})
        background = svg.rect(0, 0, spacing, spacing, {"fill": theme.background})
        parts.append(
            svg.element(
                "pattern",
                {
                    "id": pattern_id,
                    "width": spacing,
                    "height": spacing,
                    "patternUnits": "userSpaceOnUse",
                    "patternTransform": f"rotate({svg.fmt(angle)})",
                },
                [background, stripe],
            )
        )
        attrs: dict[str, svg.AttrValue] = {
            "stroke": f"url(#{pattern_id})",
            "stroke-width": width,
            "stroke-linecap": "round" if 0 < i < len(runs) - 1 else "butt",
        }
        if len(run) == 2:
            parts.append(svg.element("line", {"x1": ax, "y1": ay, "x2": bx, "y2": by, **attrs}))
        else:
            parts.append(_polyline(run, attrs))
    return parts


def line(
    pts: Sequence[Point],
    status: Status,
    flow: Flow | None,
    theme: Theme,
    draw: LineDraw,
    line_id: str = "line",
    arrow_at: float | None = None,
    arrow_avoid: Point | None = None,
    back: Flow | None = None,
    joined: tuple[bool, bool] = (False, False),
    arrows: bool = True,
) -> LineParts:
    """Render a line.

    A plain line is ``theme.line_width`` wide; a wavy line is a plain line
    along a sine wave across the route (``_wave_runs``). A cased line is a hollow pipe
    ``theme.casing_width`` wide with ``theme.casing_wall`` walls; while
    ``flow`` is set (rate above the flow threshold) its hollow gets a solid
    core, and a blank hollow means no flow. Severity patterns:
    caution dashes the core (shown even without flow; an uncased line's stroke
    is dashed instead);
    warning hatches the pipe's interior, forcing casing on so stripes have
    room (a wavy line becomes a wavy pipe); unavailable is dotted. ``flow``
    draws a harpoon beside the line pointing along (FORWARD) or against
    (REVERSE) the point order, at fraction ``arrow_at`` of its length
    (default: the middle of the longest segment) on the side away from
    ``arrow_avoid`` (see ``_arrow``). ``back``
    (a two-way line's other direction) draws a second harpoon level with it on
    the other side; the core is solid while either flows. ``arrows`` off
    draws no harpoons (the core still shows flow). ``joined`` flags ends
    (first, last) that meet other lines at a node: a core runs half its
    width past them, so cores meeting at a corner leave no notch.
    ``line_id`` keeps hatch pattern ids unique on the page. ``half_width``
    includes a wave's amplitude, so arrows and labels clear its crests.
    """
    if len(pts) < 2:
        return LineParts("", "", "", 0.0)
    color = theme.color(status)
    runs = _wave_runs(pts) if draw is LineDraw.WAVY else [list(s) for s in pairwise(pts)]
    path = [runs[0][0], *(p for run in runs for p in run[1:])]
    swing = WAVE_AMPLITUDE if draw is LineDraw.WAVY else 0.0
    if draw is LineDraw.CASED or status is Status.WARNING:
        outer = theme.casing_width
        # Walls are solid except when unavailable (dotted); caution lives in the core.
        if status is Status.UNAVAILABLE:
            shell = _dotted_walls(path, outer, theme.casing_wall, color)
        else:
            shell = _polyline(path, {"stroke": color, "stroke-width": outer})
        hollow = max(outer - 2 * theme.casing_wall, MIN_HOLLOW)
        parts: list[str] = []
        if status is Status.WARNING:
            bore = "".join(_hatch(line_id, runs, hollow, color, theme))
        else:
            bore = _polyline(path, {"stroke": theme.background, "stroke-width": hollow})
            core = hollow - 2 * theme.core_inset
            core_path = _reach(path, joined, core / 2)
            if core > 0 and status is Status.CAUTION:
                # Dashed core: caution, whether or not anything flows (the arrow
                # shows flow). Dashes scale with the pipe so they stay legible.
                dash, gap = (outer * k for k in CAUTION_DASH)
                parts.append(
                    _polyline(
                        core_path,
                        {
                            "stroke": color,
                            "stroke-width": core,
                            "stroke-dasharray": f"{svg.fmt(dash)} {svg.fmt(gap)}",
                        },
                    )
                )
            elif core > 0 and (flow is not None or back is not None):
                # Solid core: something is flowing. A blank pipe means no flow.
                parts.append(_polyline(core_path, {"stroke": color, "stroke-width": core}))
        half = outer / 2 + swing
    else:
        width = theme.line_width
        shell = bore = ""
        attrs = {"stroke": color, "stroke-width": width, **_pattern(status, theme, width)}
        parts = [_polyline(path, attrs)]
        half = width / 2 + swing
    if flow is not None and arrows:
        parts.append(_arrow(pts, flow, half, color, arrow_at, arrow_avoid))
    if back is not None and arrows:
        parts.append(_arrow(pts, back, half, color, arrow_at, arrow_avoid, opposite=True))
    return LineParts(shell, bore, "".join(parts), half)


def arrow_reach(half: float) -> float:
    """How far a harpoon beside a line ``2 * half`` wide reaches from its center."""
    width = max(2 * half, ARROW_MIN_WIDTH)
    return half + width * (ARROW_GAP + ARROW_DEPTH)
