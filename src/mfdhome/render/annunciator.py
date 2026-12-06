"""Alert tiles grouped under system plates: the alert panel (every alert, framed by
system) and the band below a page on a taller display."""

from __future__ import annotations

from dataclasses import replace

from mfdhome.model.binding import Status
from mfdhome.model.page import AlertPanelElement
from mfdhome.model.state import StateSnapshot
from mfdhome.render.alerts import AlertView, TileView
from mfdhome.symbols import svg
from mfdhome.symbols.tile import PLATE_HEIGHT, TILE_HEIGHT, TILE_WIDTH, plate, tile
from mfdhome.themes.theme import Theme

#: Space between neighboring tiles: their e-paper rings stay apart.
TILE_GAP = 16.0
#: A panel group's frame stands ``FRAME_PAD`` outside its tiles (clear of their
#: rings), with the plate centered on its top line, ``PLATE_DROP`` above the
#: first tile. Frames sit ``FRAME_GAP`` apart across, and ``GROUP_GAP`` above
#: the next group's plate.
FRAME_PAD = 10.0
PLATE_DROP = 32.0
FRAME_GAP = 20.0
GROUP_GAP = 16.0
#: Height of a framed group without tiles (plate above its line, plate to the
#: first tile, last tile to the frame's bottom), less one tile gap.
_GROUP_BASE = PLATE_HEIGHT / 2 + PLATE_DROP + FRAME_PAD - TILE_GAP

#: How lit tiles rank when they are counted on a ``+N`` tile.
_RANK = {Status.ACTIVE: 0, Status.CAUTION: 1, Status.WARNING: 2}


def fit(tiles: list[TileView], room: int) -> list[TileView]:
    """At most ``room`` tiles. Dark tiles give way first, from the end; if lit ones
    still don't fit, the last slot counts the rest (``+N``), drawn like the worst
    of them, so a lit alert is never hidden without a trace."""
    tiles = list(tiles)
    while len(tiles) > room and (dark := [i for i, t in enumerate(tiles) if not t.look.status]):
        del tiles[dark[-1]]
    if len(tiles) <= room or room < 1:
        return tiles[: max(room, 0)]
    kept, rest = tiles[: room - 1], tiles[room - 1 :]  # every one lit now
    worst = max(rest, key=lambda t: _RANK.get(t.look.status or Status.ACTIVE, 0)).look
    look = replace(worst, attention=any(t.look.attention for t in rest))
    return [*kept, TileView(f"+{len(rest)}", look, tuple(a for t in rest for a in t.alerts))]


def _tile(x: float, y: float, view: TileView, theme: Theme) -> str:
    return tile(x, y, view.label, view.look, theme)


def alert_panel(
    element: AlertPanelElement, view: AlertView, state: StateSnapshot, theme: Theme, grow: float
) -> str:
    """Every alert of the panel's systems: each system's tiles in a column, framed in
    the plate color, its plate on the frame's top line. Systems stack down a column
    while they fit, then start the next; ``grow`` extends the box downward (on a
    display taller than the page). A group too tall for a whole column is ``fit``."""
    left, top = element.at
    width, height = element.size
    bottom = top + height + grow
    frame_width = TILE_WIDTH + 2 * FRAME_PAD
    columns = max(1, int((width + FRAME_GAP) // (frame_width + FRAME_GAP)))
    used = columns * frame_width + (columns - 1) * FRAME_GAP
    first_x = left + (width - used) / 2 + frame_width / 2
    pitch = TILE_HEIGHT + TILE_GAP
    frames: list[str] = []
    tiles: list[str] = []
    plates: list[str] = []
    column, y = 0, top
    for system in element.systems:
        views = view.tiles(system, state)
        if not views:
            continue
        if y > top and y + _GROUP_BASE + pitch * len(views) > bottom:
            column, y = column + 1, top
        if column == columns:
            break
        views = fit(views, int((bottom - y - _GROUP_BASE) // pitch))
        x = first_x + column * (frame_width + FRAME_GAP)
        line = y + PLATE_HEIGHT / 2
        first = line + PLATE_DROP + TILE_HEIGHT / 2
        frame_bottom = first + (len(views) - 1) * pitch + TILE_HEIGHT / 2 + FRAME_PAD
        frames.append(
            svg.rect(
                x - frame_width / 2,
                line,
                frame_width,
                frame_bottom - line,
                {
                    "fill": "none",
                    "stroke": theme.plate_color,
                    "stroke-width": theme.symbol_stroke_width * 0.75,
                },
            )
        )
        tiles.extend(_tile(x, first + i * pitch, v, theme) for i, v in enumerate(views))
        system_label = view.systems[system].label if system in view.systems else system
        plates.append(plate(x, line, system_label, theme))
        y = frame_bottom + GROUP_GAP
    return "".join(frames + tiles + plates)
