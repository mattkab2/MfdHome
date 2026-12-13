"""Displays taller than their pages (a 4:3 e-paper panel for 5:3 pages): the canvas
grows, the page keeps the top, an annunciator band fills the space below it and the
bottom strip moves to the display's bottom. Also the grayscale e-paper theme."""

import io
import re
from pathlib import Path

import pytest
from PIL import Image
from syrupy.assertion import SnapshotAssertion

from mfdhome.config import ConfigError, load_config
from mfdhome.config.load import load_displays
from mfdhome.layout.anchors import Box
from mfdhome.mfd import AlertState, Phase
from mfdhome.model import Page
from mfdhome.render import render_page
from mfdhome.render.annunciator import band, band_layout
from mfdhome.render.controls import Controls
from mfdhome.render.page import band_box, canvas_height
from mfdhome.render.panels import GRAY16, PANELS
from mfdhome.render.raster import rasterize
from mfdhome.themes import EINK_GRAY, LCD, Target
from tests.support import (
    T0,
    board_from,
    config_page,
    fixture_state,
    image_colors,
    load_test_config,
    view,
)

PAGE = Page("p", "P", 1000, 600)
E1003 = Target("e1003", 1872, 1404)  # 4:3
EMPTY = board_from("status_clear")
PLATE = re.compile(r'<polygon points="[\d.]+,[\d.]+ [^"]*"[^>]*/><text x="([\d.]+)" y="([\d.]+)"')
TILE = re.compile(r'<rect x="([\d.]+)" y="([\d.]+)" width="108" height="48"')


class TestCanvas:
    def test_a_taller_display_grows_the_canvas(self) -> None:
        assert canvas_height(PAGE, E1003) == 750
        assert canvas_height(PAGE, Target("t", 1280, 800)) == 600  # 25 extra: letterboxed
        assert canvas_height(PAGE, Target("t", 1920, 1080)) == 600  # wider: pillarboxed
        assert canvas_height(PAGE, Target("t", 1000, 600)) == 600

    def test_band_box_between_page_and_strip(self) -> None:
        assert band_box(PAGE, 750) == Box(0, 565, 1000, 705)  # rings clear of 560 and 710


class TestBand:
    """The band: each of the page's systems, its plate and then its tiles."""

    STATE = fixture_state("status_clear")

    def layout(self, systems: tuple[str, ...]) -> list[tuple[str, float, float]]:
        drawn, _ = band(Box(0, 565, 1000, 705), systems, view(EMPTY), self.STATE, LCD)
        plates = [("plate", float(x), float(y)) for x, y in PLATE.findall(drawn)]
        tiles = [("tile", float(x) + 54, float(y) + 24) for x, y in TILE.findall(drawn)]
        return plates + tiles

    def test_a_row_each_while_rows_remain(self) -> None:
        _, shown = band(Box(0, 565, 1000, 705), ("GRID", "BATT"), view(EMPTY), {}, LCD)
        assert shown == ("GRID", "BATT")
        assert self.layout(("GRID", "BATT")) == [
            ("plate", 81.0, 603.0),  # 10 from its first tile
            ("plate", 81.0, 667.0),
            ("tile", 195.0, 603.0),  # GRID's two alerts, 14 apart
            ("tile", 317.0, 603.0),
            ("tile", 195.0, 667.0),  # BATT's two
            ("tile", 317.0, 667.0),
        ]

    def test_short_systems_share_a_row_once_rows_run_out(self) -> None:
        # Eight slots a row: SEC's five fill the first; FIRE and WX share the second.
        plates = [p for p in self.layout(("SEC", "FIRE", "WX")) if p[0] == "plate"]
        assert plates == [("plate", 81.0, 603.0), ("plate", 81.0, 667.0), ("plate", 447.0, 667.0)]

    def test_a_long_system_wraps_under_its_tiles(self) -> None:
        drawn, _ = band(Box(0, 565, 1000, 705), ("HVAC",), view(EMPTY), self.STATE, LCD)
        rows = sorted({y for kind, _, y in self.layout(("HVAC",)) if kind == "tile"})
        assert rows == [603.0, 667.0]
        assert "<polyline" in drawn  # the lead from the plate to the second row

    def test_a_system_without_alerts_takes_no_row(self) -> None:
        _, shown = band(Box(0, 565, 1000, 705), ("NOPE", "GRID"), view(EMPTY), {}, LCD)
        assert shown == ("GRID",)
        assert self.layout(("NOPE", "GRID"))[0] == ("plate", 81.0, 603.0)  # the first row

    def test_a_long_system_keeps_to_rows_later_systems_dont_need(self) -> None:
        systems = ("HVAC", "NET", "GRID", "BATT")
        placed = band_layout(Box(0, 565, 1000, 705), systems, view(EMPTY), self.STATE)
        # Eight slots a row. HVAC's nine dark tiles are cut to its own row (the
        # last two give way), so NET, GRID and BATT share the second.
        assert [p.system for p in placed] == ["HVAC", "NET", "GRID", "BATT"]
        hvac = placed[0]
        assert len(hvac.tiles) == 7 and not hvac.lead
        assert {t.y for p in placed[1:] for t in p.tiles} == {667.0}

    def test_systems_without_room_are_left_out(self) -> None:
        systems = ("SEC", "HVAC", "NET", "GRID")
        _, shown = band(Box(0, 565, 1000, 705), systems, view(EMPTY), self.STATE, LCD)
        assert shown == ("SEC", "HVAC")  # a row each; nothing fits beside HVAC's

    def test_lit_tiles_come_first_worst_first(self) -> None:
        board = {
            "hvac_fault": AlertState(Phase.ACTIVE_ACKED, T0),  # caution, acknowledged
            "furnace_filter_overdue": AlertState(Phase.ACTIVE_UNACKED, T0),  # advisory
            "freeze_risk": AlertState(Phase.CLEARED_UNACKED, T0),  # warning, cleared
            "main_not_heating": AlertState(Phase.ACTIVE_UNACKED, T0),  # caution
        }
        placed = band_layout(Box(0, 565, 1000, 705), ("HVAC",), view(board), self.STATE)
        ids = [t.view.alerts for t in placed[0].tiles]
        assert ids[:4] == [
            ("freeze_risk",),
            ("main_not_heating",),  # unacknowledged before acknowledged
            ("hvac_fault",),
            ("furnace_filter_overdue",),
        ]
        dark = [a[0] for a in ids[4:]]  # then the dark ones, in alerts.yaml order
        order = [a.id for a in load_test_config().alerts.alerts if a.id in dark]
        assert dark == order and len(dark) == 5

    def test_a_cut_system_counts_its_lit_tiles(self) -> None:
        names = [a.id for a in load_test_config().alerts.alerts if a.system == "HVAC"]
        board = {a: AlertState(Phase.ACTIVE_UNACKED, T0) for a in names}
        placed = band_layout(Box(0, 565, 1000, 705), ("HVAC", "NET"), view(board), self.STATE)
        last = placed[0].tiles[-1].view
        assert len(placed[0].tiles) == 7 and last.label == f"+{len(names) - 6}"
        assert len(last.alerts) == len(names) - 6  # a tap acknowledges every one it counts

    def test_rendered_band_and_strip_at_the_bottom(self) -> None:
        board = board_from("electrical_islanded")
        svg = render_page(
            config_page("electrical"),
            fixture_state("electrical_islanded"),
            LCD,
            E1003,
            view(board),
            Controls(),
        )
        assert 'viewBox="0 0 1000 750"' in svg
        drawn = svg[svg.index('<g id="annunciator">') : svg.index('<g id="banner">')]
        assert ">GRID<" in drawn and ">BATT<" in drawn and ">LOST<" in drawn
        assert re.search(r'<g id="banner"><g class="attn"><rect x="\d+" y="710"', svg)

    def test_no_band_without_room_or_systems(self) -> None:
        tablet = render_page(config_page("electrical"), {}, LCD, Target("t", 1280, 800))
        assert 'id="annunciator"' not in tablet
        assert 'id="annunciator"' not in render_page(PAGE, {}, LCD, E1003)

    def test_pages_name_known_systems(self, tmp_path: Path) -> None:
        (tmp_path / "pages").mkdir()
        (tmp_path / "alerts.yaml").write_text("systems: {GRID: {label: GRID}}\n")
        (tmp_path / "pages" / "p.yaml").write_text(
            "page: p\ntitle: P\ncanvas: {width: 1000, height: 600}\nannunciator: [GRID, FOO]\n"
        )
        with pytest.raises(ConfigError, match=r"annunciator\[1\]: unknown system 'FOO'"):
            load_config(tmp_path)


class TestGrayTheme:
    def test_only_on_panels_with_grays(self, tmp_path: Path) -> None:
        assert not PANELS["gray4"].unsupported(EINK_GRAY)
        assert not PANELS["gray16"].unsupported(EINK_GRAY)
        path = tmp_path / "displays.yaml"
        path.write_text(
            "displays:\n  p: {theme: eink_gray, size: [800, 480], home: s, panel: mono}\n"
        )
        with pytest.raises(ConfigError, match="mono"):
            load_displays(path, {"s"})

    def test_structure_recedes_in_gray(self) -> None:
        svg = render_page(config_page("security"), {}, EINK_GRAY, E1003)
        assert 'stroke="#555555"' in svg  # walls and rooms
        assert set(re.findall(r"#[0-9a-fA-F]{6}", svg)) <= EINK_GRAY.palette()


def test_e1003_snapshot(svg_snapshot: SnapshotAssertion, png_snapshot: SnapshotAssertion) -> None:
    """The Electrical page on a 10.3-inch 16-gray panel, islanded, with GRID and BATT
    in the band."""
    board = board_from("electrical_islanded")
    svg = render_page(
        config_page("electrical"),
        fixture_state("electrical_islanded"),
        EINK_GRAY,
        E1003,
        view(board),
        Controls(),
        "AVG 5M\nAS OF 14:05",
    )
    assert svg == svg_snapshot
    png = rasterize(svg, GRAY16, EINK_GRAY.background)
    image = Image.open(io.BytesIO(png))
    assert image.size == (1872, 1404)
    assert image_colors(image) <= set(GRAY16.colors)
    assert png == png_snapshot
