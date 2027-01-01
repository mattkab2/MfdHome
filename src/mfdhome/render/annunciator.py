"""Alert tiles grouped under system plates: the alert panel (every alert, framed by
system) and the band below a page on a taller display."""

from __future__ import annotations

from dataclasses import dataclass, replace

from mfdhome.layout.anchors import Box
from mfdhome.layout.path import Point
from mfdhome.model.binding import Status
from mfdhome.model.page import AlertPanelElement
from mfdhome.model.state import StateSnapshot
from mfdhome.model.style import DEFAULT_STYLE, Style, TileStyle
from mfdhome.render.alerts import AlertView, TileView
from mfdhome.symbols import svg
from mfdhome.symbols.tile import (
    PANEL_TILE,
    PLATE_HEIGHT,
    RING_OUTSET,
    TILE_HEIGHT,
    plate,
    tile,
)
from mfdhome.themes.theme import Theme

#: Space between neighboring tiles (``Style.gap_across``, ``gap_down``) keeps their
#: e-paper rings apart; the defaults fit nine band slots in 1000 units. An alert
#: panel's column is laid out for ``Style.panel_slot`` (six columns of frames 140
#: wide by default, the tiles centered in them).
#: A panel group's frame stands ``FRAME_PAD`` outside its slot (above and below
#: its tiles, clear of their rings), with the plate centered on its top line,
#: ``PLATE_DROP`` above the first tile. Frames sit ``FRAME_GAP`` apart across,
#: and ``GROUP_GAP`` above the next group's plate.
FRAME_PAD = 10.0
PLATE_DROP = 32.0
FRAME_GAP = 20.0
GROUP_GAP = 16.0


def _group_base(gap_down: float) -> float:
    """Height of a framed group without tiles (plate above its line, plate to the
    first tile, last tile to the frame's bottom), less one tile gap."""
    return PLATE_HEIGHT / 2 + PLATE_DROP + FRAME_PAD - gap_down


#: In the band, a plate sits this close to its first tile.
PLATE_GAP = 10.0

#: How lit tiles rank when they are counted on a ``+N`` tile.
_RANK = {Status.ACTIVE: 0, Status.CAUTION: 1, Status.WARNING: 2}


def fit(tiles: list[TileView], room: int) -> list[TileView]:
    """At most ``room`` tiles. Dark tiles give way first, from the end; if lit ones
    still don't fit, the last slot counts the rest (``+N``), drawn like the worst
    of them (cleared only if every one at that severity is), so a lit alert is
    never hidden without a trace."""
    tiles = list(tiles)
    while len(tiles) > room and (dark := [i for i, t in enumerate(tiles) if not t.look.status]):
        del tiles[dark[-1]]
    if len(tiles) <= room or room < 1:
        return tiles[: max(room, 0)]
    kept, rest = tiles[: room - 1], tiles[room - 1 :]  # every one lit now
    worst = max(rest, key=lambda t: _RANK.get(t.look.status or Status.ACTIVE, 0)).look
    attention = any(t.look.attention for t in rest)
    cleared = all(t.look.cleared for t in rest if t.look.status is worst.status)
    dots = frozenset().union(*(t.look.dots for t in rest))
    look = replace(worst, cleared=cleared, attention=attention, dots=dots)
    return [*kept, TileView(f"+{len(rest)}", look, tuple(a for t in rest for a in t.alerts))]


def by_severity(tiles: list[TileView]) -> list[TileView]:
    """Lit tiles first, worst first (unacknowledged before acknowledged, active before
    cleared), then dark ones; alerts.yaml order otherwise (a stable sort)."""

    def key(t: TileView) -> tuple[int, bool, bool]:
        if t.look.status is None:
            return (1, False, False)
        return (-1 - _RANK.get(t.look.status, 0), not t.look.attention, t.look.cleared)

    return sorted(tiles, key=key)


def _tile(placed: Placed, style: TileStyle, theme: Theme) -> str:
    view = placed.view
    return tile(placed.x, placed.y, view.label, view.look, theme, view.alerts, style, chart=True)


def _system_label(view: AlertView, system: str) -> str:
    return view.systems[system].label if system in view.systems else system


def _stroke(theme: Theme) -> svg.Attrs:
    """Frames and connectors: thin lines in the plate color (never patterned)."""
    width = theme.symbol_stroke_width * 0.75
    return {"fill": "none", "stroke": theme.plate_color, "stroke-width": width}


@dataclass(frozen=True)
class Placed:
    """A tile centered at (``x``, ``y``)."""

    x: float
    y: float
    view: TileView


@dataclass(frozen=True)
class SystemPlacement:
    """Where one system goes: its plate's center and label, its tiles (drawn in
    ``style``), and in the alert panel its frame (in the band, a lead from the
    plate when its tiles wrap)."""

    system: str
    plate: Point
    label: str
    tiles: tuple[Placed, ...]
    frame: Box | None = None
    lead: tuple[Point, ...] = ()
    style: TileStyle = PANEL_TILE


def band_layout(
    box: Box,
    systems: tuple[str, ...],
    view: AlertView,
    state: StateSnapshot,
    style: Style = DEFAULT_STYLE,
) -> list[SystemPlacement]:
    """Where the band's systems go in ``box``: each system's plate, then its tiles,
    worst first (``by_severity``).

    Each system starts a row while rows remain for the rest; after that, a short
    one shares a row if it fits whole. A long one wraps under its own tiles, a
    lead from its plate, but only into rows no later system needs: past that it
    is ``fit`` (dark tiles give way, lit ones are counted). Systems that find no
    room are left out."""
    width, across, down = style.band_tile.width, style.gap_across, style.gap_down
    pitch_x, pitch_y = width + across, TILE_HEIGHT + down
    columns = int((box.right - box.left - 2 * RING_OUTSET + across) // pitch_x)
    rows = int((box.bottom - box.top + down) // pitch_y)
    x0 = box.cx - (columns - 1) * pitch_x / 2
    y0 = box.cy - (rows - 1) * pitch_y / 2

    def at(row: int, column: int) -> tuple[float, float]:
        return x0 + column * pitch_x, y0 + row * pitch_y

    out = []
    row, column = -1, columns
    shown = [(s, by_severity(found)) for s in systems if (found := view.tiles(s, state))]
    for n, (system, views) in enumerate(shown):
        later = len(shown) - n - 1
        if column + 1 + len(views) > columns or later < rows - row - 1:
            row, column = row + 1, 0
        if row >= rows:
            continue
        spare = max(rows - row - 1 - later, 0)  # rows below that no later system needs
        views = fit(views, columns - column - 1 + spare * (columns - 1))
        x, y = at(row, column)
        x += (width - style.key_width) / 2 + across - PLATE_GAP  # beside its first tile
        first, start = column, row
        tiles = []
        for v in views:
            column += 1
            if column == columns:
                row, column = row + 1, first + 1
            tiles.append(Placed(*at(row, column), v))
        lead: tuple[Point, ...] = ()
        if row > start:  # wrapped: lead from the plate to the next row
            end = at(start + 1, first + 1)[0] - width / 2 - PLATE_GAP
            down = at(start + 1, 0)[1]
            lead = ((x, y + PLATE_HEIGHT / 2), (x, down), (end, down))
        column += 1
        label = _system_label(view, system)
        out.append(
            SystemPlacement(system, (x, y), label, tuple(tiles), lead=lead, style=style.band_tile)
        )
    return out


def band(
    box: Box,
    systems: tuple[str, ...],
    view: AlertView,
    state: StateSnapshot,
    theme: Theme,
    style: Style = DEFAULT_STYLE,
) -> tuple[str, tuple[str, ...]]:
    """The band's rows of tiles in ``box`` (see :func:`band_layout`). Returns the
    drawing and the systems shown (those that found no room are left out)."""
    parts: list[str] = []
    placements = band_layout(box, systems, view, state, style)
    for placed in placements:
        if placed.lead:
            parts.insert(0, svg.polyline(list(placed.lead), _stroke(theme)))
        parts.append(plate(*placed.plate, placed.label, theme, style.key_width))
        parts.extend(_tile(t, placed.style, theme) for t in placed.tiles)
    return "".join(parts), tuple(p.system for p in placements)


def alert_panel_layout(
    element: AlertPanelElement,
    view: AlertView,
    state: StateSnapshot,
    grow: float,
    style: Style = DEFAULT_STYLE,
) -> list[SystemPlacement]:
    """Where the panel's systems go: each system's tiles in a column, framed, its
    plate on the frame's top line. Systems stack down a column while they fit,
    then start the next; ``grow`` extends the box downward (on a display taller
    than the page). A group too tall for a whole column is ``fit``."""
    left, top = element.at
    width, height = element.size
    bottom = top + height + grow
    frame_width = style.panel_slot + 2 * FRAME_PAD
    columns = max(1, int((width + FRAME_GAP) // (frame_width + FRAME_GAP)))
    used = columns * frame_width + (columns - 1) * FRAME_GAP
    first_x = left + (width - used) / 2 + frame_width / 2
    pitch, base = TILE_HEIGHT + style.gap_down, _group_base(style.gap_down)
    out = []
    column, y = 0, top
    for system in element.systems:
        views = view.tiles(system, state)
        if not views:
            continue
        if y > top and y + base + pitch * len(views) > bottom:
            column, y = column + 1, top
        if column == columns:
            break
        views = fit(views, int((bottom - y - base) // pitch))
        x = first_x + column * (frame_width + FRAME_GAP)
        line = y + PLATE_HEIGHT / 2
        first = line + PLATE_DROP + TILE_HEIGHT / 2
        frame_bottom = first + (len(views) - 1) * pitch + TILE_HEIGHT / 2 + FRAME_PAD
        frame = Box(x - frame_width / 2, line, x + frame_width / 2, frame_bottom)
        tiles = tuple(Placed(x, first + i * pitch, v) for i, v in enumerate(views))
        label = _system_label(view, system)
        out.append(SystemPlacement(system, (x, line), label, tiles, frame, style=style.panel_tile))
        y = frame_bottom + GROUP_GAP
    return out


def alert_panel(
    element: AlertPanelElement,
    view: AlertView,
    state: StateSnapshot,
    theme: Theme,
    grow: float,
    style: Style = DEFAULT_STYLE,
) -> str:
    """Every alert of the panel's systems (see :func:`alert_panel_layout`): frames
    in the plate color, then tiles, then plates."""
    placements = alert_panel_layout(element, view, state, grow, style)
    frames = [
        svg.rect(f.left, f.top, f.right - f.left, f.bottom - f.top, _stroke(theme))
        for p in placements
        if (f := p.frame) is not None
    ]
    tiles = [_tile(t, p.style, theme) for p in placements for t in p.tiles]
    plates = [plate(*p.plate, p.label, theme, style.key_width) for p in placements]
    return "".join(frames + tiles + plates)
