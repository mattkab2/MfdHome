"""Alert tiles under system plates: fitting tiles into room, and the alert panel."""

import re

import pytest
from syrupy.assertion import SnapshotAssertion

from mfdhome.model import AlertPanelElement, Status
from mfdhome.render import render_page
from mfdhome.render.alerts import TileView
from mfdhome.render.annunciator import alert_panel, fit
from mfdhome.render.panels import GRAY4, MONO
from mfdhome.symbols.tile import TileLook
from mfdhome.themes import EINK_GRAY, EINK_MONO, LCD, Target, Theme
from tests.support import board_from, config_page, fixture_state, load_test_config, view

CONFIG = load_test_config()
E1003 = Target("e1003", 1872, 1404)
TABLET = Target("tablet", 1280, 768)
MIXED = board_from("status_raised", "status_mixed", acks=("wan_down", "high_wind"))


def dark(label: str) -> TileView:
    return TileView(label, TileLook(None), (label,))


def lit(label: str, status: Status, attention: bool = False) -> TileView:
    return TileView(label, TileLook(status, attention=attention), (label,))


class TestFit:
    def test_dark_tiles_give_way_from_the_end(self) -> None:
        tiles = [dark("a"), lit("b", Status.CAUTION), dark("c"), dark("d")]
        assert [t.label for t in fit(tiles, 3)] == ["a", "b", "c"]
        assert [t.label for t in fit(tiles, 1)] == ["b"]
        assert fit(tiles, 4) == tiles

    def test_lit_tiles_that_dont_fit_are_counted(self) -> None:
        tiles = [
            lit("a", Status.ACTIVE),
            lit("b", Status.CAUTION, attention=True),
            lit("c", Status.WARNING),
            dark("d"),
        ]
        a, more = fit(tiles, 2)
        assert a == tiles[0]
        assert more.label == "+2" and more.alerts == ("b", "c")
        assert more.look == TileLook(Status.WARNING, attention=True)  # worst, and unacknowledged
        assert fit(tiles, 0) == []

    def test_a_count_is_cleared_only_when_all_its_worst_are(self) -> None:
        def cleared(label: str, status: Status) -> TileView:
            return TileView(label, TileLook(status, cleared=True), (label,))

        tiles = [lit("a", Status.ACTIVE), cleared("b", Status.CAUTION), lit("c", Status.CAUTION)]
        assert not fit(tiles, 2)[1].look.cleared  # c is still active
        tiles[2] = cleared("c", Status.CAUTION)
        assert fit(tiles, 2)[1].look.cleared


def test_tiles_show_each_alert_in_order() -> None:
    tiles = view(MIXED).tiles("LEAK", fixture_state("status_mixed"))
    assert [(t.label, t.look) for t in tiles] == [
        (
            "LEAK",
            TileLook(Status.WARNING, cleared=True, attention=True, dots=frozenset({2}), filled=3),
        ),
    ]
    no_data = view(MIXED).tiles("FIRE", {})
    assert [(t.label, t.look) for t in no_data] == [
        (
            "SMOKE",
            TileLook(None, unavailable=True, dots=frozenset({2})),
        ),  # nothing it reads has data
        ("OFFLINE", TileLook(None, unavailable=True, dots=frozenset({1}))),
    ]


def panel(svg: str) -> str:
    return svg[svg.index('<g id="panel">') :]


def test_panel_frames_each_system_under_its_plate() -> None:
    svg = panel(render_page(config_page("alerts"), {}, LCD, TABLET, view(EMPTY)))
    frames = re.findall(r'<rect x="([\d.]+)" y="([\d.]+)" width="140" height="([\d.]+)"', svg)
    systems = list(CONFIG.alerts.systems)
    assert len(frames) == len(systems) == svg.count("<polygon")  # a plate on every frame
    # Six columns fit the 940-wide box, 160 apart; short systems stack.
    columns = sorted({float(x) for x, _, _ in frames})
    assert columns == [30.0, 190.0, 350.0, 510.0, 670.0, 830.0][: len(columns)]
    assert ("30", "74", "154") in frames  # GRID's 2 tiles: 46 + 64 each, less the plate's top
    assert ("30", "264", "154") in frames  # BATT's plate 16 under GRID's frame


EMPTY = board_from("status_clear")


def test_panel_grows_on_a_taller_display() -> None:
    element = AlertPanelElement("p", (30, 54), (160, 300), ("HVAC",))
    tiles = lambda grow: alert_panel(element, view(EMPTY), {}, LCD, grow).count("<rect")  # noqa: E731
    assert tiles(0) == 1 + 3  # the frame, and the 3 tiles that fit
    assert tiles(150) == 1 + 6  # two rows more


def test_panel_is_built_with_every_system_by_default() -> None:
    [_, element] = config_page("alerts").elements
    assert isinstance(element, AlertPanelElement)
    assert element.systems == tuple(CONFIG.alerts.systems)


def test_plates_are_in_the_panel_palette() -> None:
    assert EINK_GRAY.plate_color == "#444444" and LCD.plate_color == "#a89984"
    assert "#444444" in EINK_GRAY.palette()
    assert not GRAY4.unsupported(EINK_GRAY)  # a gray between its grays: quantized to #555555
    assert MONO.unsupported(EINK_GRAY)  # no grays to quantize to


@pytest.mark.parametrize(
    ("theme", "target"),
    [(LCD, TABLET), (EINK_GRAY, E1003), (EINK_MONO, E1003)],
    ids=["lcd", "eink_gray", "eink_mono"],
)
def test_alert_panel_snapshot(
    theme: Theme, target: Target, svg_snapshot: SnapshotAssertion
) -> None:
    svg = render_page(
        config_page("alerts"), fixture_state("status_mixed"), theme, target, view(MIXED)
    )
    assert svg == svg_snapshot
