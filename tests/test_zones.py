"""Touch zones: where a touch on a panel acknowledges, from the same layout as the
drawing, and how display pixels map onto the canvas."""

import re
from dataclasses import replace

from mfdhome.layout.anchors import Box
from mfdhome.model import AlertPanelElement, Page
from mfdhome.model.style import DEFAULT_STYLE
from mfdhome.render import render_page
from mfdhome.render.alerts import AlertView
from mfdhome.render.controls import Controls
from mfdhome.render.zones import TouchMap, TouchZone, touch_map
from mfdhome.themes import LCD, Target
from tests.support import board_from, config_page, fixture_state, view

E1003 = Target("e1003", 1872, 1404)
WIDE = Target("wide", 1000, 600)
#: A drawn tile: its group's alerts and its rectangle.
TILE = re.compile(
    r'<g (?:class="attn" )?data-ack="([^"]+)"(?: data-chart="")?>'
    r'<rect x="([\d.]+)" y="([\d.]+)" width="108" height="48"'
)

#: A drawn soft key: its slot and its corner.
KEY = re.compile(r'<g id="key-(\d)"><g[^>]*><rect x="([\d.]+)" y="([\d.]+)"')


def drawn_tiles(svg: str) -> set[tuple[tuple[str, ...], float, float]]:
    """Each tile drawn: its alerts and its center."""
    return {(tuple(a.split()), float(x) + 54, float(y) + 24) for a, x, y in TILE.findall(svg)}


def drawn_keys(svg: str) -> dict[str, tuple[float, float]]:
    """Each soft key drawn: its slot and its top left corner."""
    return {slot: (float(x), float(y)) for slot, x, y in KEY.findall(svg)}


def zoned_tiles(zones: TouchMap) -> set[tuple[tuple[str, ...], float, float]]:
    return {(z.alerts, z.box.cx, z.box.cy) for z in zones.zones if z.alerts}


def check_matches_drawing(page: Page, alerts: AlertView, target: Target, fixture: str) -> int:
    state = fixture_state(fixture)
    svg = render_page(page, state, LCD, target, alerts, Controls(), "AS OF 12:00")
    zones = touch_map(page, state, alerts, target, keys=True, stamped=True)
    assert zoned_tiles(zones) == drawn_tiles(svg)
    assert {z.key: (z.box.left, z.box.top) for z in zones.zones if z.key} == drawn_keys(svg)
    return len(zones.zones)


def test_system_tiles_match_the_drawing() -> None:
    board = board_from("electrical_islanded")
    assert check_matches_drawing(config_page("status"), view(board), WIDE, "electrical_islanded")


def test_alert_panel_tiles_match_the_drawing() -> None:
    board = board_from("electrical_islanded")
    systems = ("GRID", "BATT", "WATER", "HVAC", "NET", "SEC", "FIRE", "WX")
    page = Page(
        "alerts", "ALERTS", 1000, 600, (AlertPanelElement("p", (30, 54), (940, 502), systems),)
    )
    for target in (WIDE, E1003):  # the panel grows on a taller display
        assert check_matches_drawing(page, view(board), target, "electrical_islanded") > 20


def test_band_tiles_match_the_drawing() -> None:
    board = board_from("electrical_islanded")
    page = config_page("electrical")
    assert check_matches_drawing(page, view(board), E1003, "electrical_islanded")
    assert not any(not z.banner for z in touch_map(page, {}, view(board), WIDE).zones)  # no band


def test_a_tile_zone_reaches_its_ring_and_the_banner_sits_between_the_keys() -> None:
    board = board_from("electrical_islanded")
    zones = touch_map(config_page("electrical"), {}, view(board), E1003, keys=True, stamped=True)
    tile = next(z for z in zones.zones if z.alerts == ("grid_lost",))
    assert tile.box.right - tile.box.left == 108 + 10 and tile.box.bottom - tile.box.top == 48 + 10
    [banner] = [z for z in zones.zones if z.banner]
    assert banner.box == Box(200, 710, 670, 750)  # two 100-wide keys a side; the stamp 130
    quiet = touch_map(config_page("electrical"), {}, view(board_from("status_clear")), E1003)
    assert not any(z.banner for z in quiet.zones)  # no banner, nothing to touch there


def test_a_page_without_keys_has_no_key_zones() -> None:
    zones = touch_map(config_page("electrical"), {}, view(board_from("status_clear")), WIDE)
    assert not any(z.key for z in zones.zones)


def test_key_zones_follow_the_house_style() -> None:
    style = replace(DEFAULT_STYLE, key_width=120.0, key_height=60.0)
    alerts = view(board_from("status_clear"))
    zones = touch_map(config_page("electrical"), {}, alerts, WIDE, keys=True, style=style)
    assert [z.box for z in zones.zones if z.key] == [
        Box(0, 540, 120, 600), Box(120, 540, 240, 600),
        Box(760, 540, 880, 600), Box(880, 540, 1000, 600),
    ]  # fmt: skip


def test_pixels_map_onto_the_canvas_as_drawn() -> None:
    zone = TouchZone(Box(100, 100, 200, 150), ("a",))
    exact = TouchMap((zone,), 1000, 750, 1872, 1404)  # same proportions: 1.872 px a unit
    assert exact.at(1.872 * 150, 1.872 * 125) == zone
    assert exact.at(1.872 * 250, 1.872 * 125) is None
    boxed = TouchMap((zone,), 1000, 600, 1280, 800)  # letterboxed: 1.28 px a unit, 16 px bars
    assert boxed.at(150 * 1.28, 16 + 125 * 1.28) == zone
    assert boxed.at(150 * 1.28, 125 * 1.28) == zone  # still inside, 16 px higher
    assert boxed.at(150 * 1.28, 16 + 99 * 1.28) is None
