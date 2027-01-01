"""Where a touch does something on a rendered page, for displays that report touches
by position (a panel's touchscreen): its tiles, its log's rows, its banner and its soft keys.

Zones come from the same layout as the drawing (``band_layout``,
``alert_panel_layout``, ``banner_area``, ``key_boxes``), so they match the image they were
computed with. A browser needs none of this: its tiles carry
``data-ack``, its log rows ``data-log``, and its keys their ids.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime

from mfdhome.layout.anchors import Box
from mfdhome.mfd.keys import KEY_SLOTS
from mfdhome.model.page import (
    AlertPanelElement,
    Element,
    GroupElement,
    LogElement,
    Page,
    TileElement,
)
from mfdhome.model.state import StateSnapshot
from mfdhome.model.style import DEFAULT_STYLE, Style, TileStyle
from mfdhome.render.alerts import AlertView
from mfdhome.render.annunciator import SystemPlacement, alert_panel_layout, band_layout
from mfdhome.render.controls import key_boxes
from mfdhome.render.log import row_boxes
from mfdhome.render.page import band_box, banner_area, canvas_height
from mfdhome.symbols.tile import RING_OUTSET, banner_strip, tile_box
from mfdhome.themes.target import Target


@dataclass(frozen=True)
class TouchZone:
    """A box on the canvas that acknowledges ``alerts`` when touched, or, for the
    ``banner``, the alert it names; or that presses soft key ``key`` (``"1"`` to
    ``"4"``). On a tile with ``chart``, it opens the alerts' strip chart once nothing
    is left to acknowledge. ``event`` is an alert and the time of a log row about it,
    whose chart it opens."""

    box: Box
    alerts: tuple[str, ...] = ()
    banner: bool = False
    key: str | None = None
    chart: bool = False
    event: tuple[str, datetime] | None = None


@dataclass(frozen=True)
class TouchMap:
    """A rendered page's touch zones on its ``width`` x ``height`` canvas, drawn on a
    display ``width_px`` x ``height_px`` (centered, keeping its proportions)."""

    zones: tuple[TouchZone, ...]
    width: float
    height: float
    width_px: int
    height_px: int

    def at(self, x_px: float, y_px: float) -> TouchZone | None:
        """The zone under display pixel (``x_px``, ``y_px``), if any."""
        scale = min(self.width_px / self.width, self.height_px / self.height)
        x = (x_px - (self.width_px - self.width * scale) / 2) / scale
        y = (y_px - (self.height_px - self.height * scale) / 2) / scale
        return next(
            (
                z
                for z in self.zones
                if z.box.left <= x <= z.box.right and z.box.top <= y <= z.box.bottom
            ),
            None,
        )


def _tile_zone(
    x: float, y: float, alerts: tuple[str, ...], style: TileStyle, chart: bool = False
) -> TouchZone:
    """A tile's zone: the tile (in ``style``) out to its attention ring."""
    box = tile_box(x, y, style)
    pad = RING_OUTSET
    around = Box(box.left - pad, box.top - pad, box.right + pad, box.bottom + pad)
    return TouchZone(around, alerts, chart=chart)


def _walk(elements: Sequence[Element]) -> Iterator[Element]:
    for element in elements:
        yield element
        if isinstance(element, GroupElement):
            yield from _walk(element.items)


def _placed(placements: list[SystemPlacement]) -> Iterator[TouchZone]:
    for placement in placements:
        for t in placement.tiles:
            yield _tile_zone(t.x, t.y, t.view.alerts, placement.style, chart=True)


def touch_map(
    page: Page,
    state: StateSnapshot,
    alerts: AlertView,
    target: Target,
    keys: bool = False,
    stamped: bool = False,
    style: Style = DEFAULT_STYLE,
) -> TouchMap:
    """Where a touch does something on ``page`` as :func:`render_page` draws it for
    ``target`` (with soft ``keys``, with an "as of" stamp if ``stamped``): system
    tiles (their system's alerts), the alert panel's and the band's tiles (the
    alerts each stands for), the banner, if one shows, and the keys."""
    height = canvas_height(page, target)
    zones: list[TouchZone] = []
    shown: list[str] = []
    for element in _walk(page.elements):
        if isinstance(element, TileElement):
            ids = tuple(a.id for a in alerts.in_system(element.system))
            zones.append(_tile_zone(*element.at, ids, element.style))
        elif isinstance(element, AlertPanelElement):
            shown.extend(element.systems)
            grow = height - page.height
            zones.extend(_placed(alert_panel_layout(element, alerts, state, grow, style)))
        elif isinstance(element, LogElement):
            zones.extend(
                TouchZone(box, event=(row.alert.id, row.at))
                for box, row in row_boxes(element, alerts)
                if row.alert is not None
            )
    if height > page.height and page.annunciator:
        box = band_box(page, height, style)
        placements = band_layout(box, page.annunciator, alerts, state, style)
        shown.extend(p.system for p in placements)
        zones.extend(_placed(placements))
    size = (page.width, height)
    zones += strip_zones(size, alerts, shown, keys, stamped, style)
    return TouchMap(tuple(zones), page.width, height, target.width_px, target.height_px)


def strip_zones(
    size: tuple[float, float],
    alerts: AlertView,
    shown: Sequence[str],
    keys: bool,
    stamped: bool,
    style: Style,
) -> list[TouchZone]:
    """The zones of what :func:`~mfdhome.render.page.bottom_strip` draws: the banner,
    if one shows, and the keys."""
    zones = []
    if alerts.banner(shown) is not None:
        zones.append(TouchZone(banner_area(*size, keys, stamped, style), banner=True))
    if keys:
        boxes = key_boxes(banner_strip(*size, style.key_height), style.key_width)
        zones += [TouchZone(box, key=slot) for slot, box in zip(KEY_SLOTS, boxes, strict=True)]
    return zones
