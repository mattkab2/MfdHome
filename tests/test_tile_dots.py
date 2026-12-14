"""Alert tiles (0.13): 108 x 48, severity dots down the left (one in the slot of each
severity the alert can show, 0.14.4, filled to the one shown), CLR rotated down the
right, labels of up to 7 characters a line, wrapping at a space."""

import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from syrupy.assertion import SnapshotAssertion

from mfdhome.conditions import TRUE
from mfdhome.mfd import AlertState, Phase
from mfdhome.model import AlertDef, Level, Page, Severity
from mfdhome.model.alert import AlertTile, System
from mfdhome.model.page import AlertPanelElement
from mfdhome.render import render_page
from mfdhome.render.alerts import AlertView
from mfdhome.symbols.tile import tile_lines
from mfdhome.themes import LCD, THEMES, Target

T0 = datetime(2026, 1, 1, tzinfo=UTC)
A, C, W = Severity.ADVISORY, Severity.CAUTION, Severity.WARNING


def alert(
    alert_id: str,
    system: str,
    severity: Severity,
    short: str,
    levels: tuple[Level, ...] = (),
    escalate: timedelta | None = None,
) -> AlertDef:
    return AlertDef(
        alert_id, severity, system, short, TRUE, short=short, levels=levels, escalate=escalate
    )


ALERTS = (
    # ONE: one of each look
    alert("dark", "ONE", C, "DARK"),  # one hollow dot, dim, in the caution slot
    alert("door", "ONE", A, "DOOR", escalate=timedelta(hours=2)),  # lit advisory, room to rise
    alert(
        "radon",
        "ONE",
        A,
        "RADON",
        levels=(Level(A, TRUE), Level(C, TRUE, short="RADON HI")),
    ),  # escalated to its caution level: two of two, two lines
    alert("batt", "ONE", C, "BATT LO", escalate=timedelta(hours=1)),  # caution, room to rise
    alert("leak", "ONE", W, "LEAK"),  # cleared, latched: CLR
    alert("grid", "ONE", W, "GRID DIS"),  # wraps: GRID over DIS
    # MANY: more lit than its column holds, counted on a +N tile
    *(alert(f"m{i}", "MANY", C if i % 2 else A, f"M{i}") for i in range(8)),
)
BOARD = {
    "door": AlertState(Phase.ACTIVE_UNACKED, T0),
    "radon": AlertState(Phase.ACTIVE_UNACKED, T0, severity=C),
    "batt": AlertState(Phase.ACTIVE_ACKED, T0),
    "leak": AlertState(Phase.CLEARED_UNACKED, T0),
    "grid": AlertState(Phase.ACTIVE_UNACKED, T0),
    **{f"m{i}": AlertState(Phase.ACTIVE_UNACKED, T0) for i in range(8)},
}
SYSTEMS = {"ONE": System("ONE", "ONE"), "MANY": System("MANY", "MANY")}
PAGE = Page(
    "alerts", "ALERTS", 340, 500, (AlertPanelElement("p", (10, 10), (320, 440), ("ONE", "MANY")),)
)


def view(dots: bool = True) -> AlertView:
    return AlertView(ALERTS, SYSTEMS, BOARD, severity_dots=dots)


def render(theme_name: str = "lcd", dots: bool = True) -> str:
    return render_page(PAGE, {}, THEMES[theme_name], Target("t", 340, 500), view(dots))


@pytest.mark.parametrize("theme", sorted(THEMES))
def test_tiles_snapshot(theme: str, svg_snapshot: SnapshotAssertion) -> None:
    assert render(theme) == svg_snapshot


def looks(system: str) -> list[tuple[str, frozenset[int], int]]:
    return [(t.label, t.look.dots, t.look.filled) for t in view().tiles(system, {})]


def test_a_dot_for_each_severity_it_can_show_filled_to_the_one_shown() -> None:
    a, c, w = 0, 1, 2  # slots
    assert looks("ONE") == [
        ("DARK", frozenset({c}), 0),
        ("DOOR", frozenset({a, c}), 1),  # an advisory that escalates can show a caution
        ("RADON HI", frozenset({a, c}), 2),
        ("BATT LO", frozenset({c, w}), 2),  # a caution that escalates: no advisory dot
        ("LEAK", frozenset({w}), 3),  # a warning only: one dot, in the warning slot
        ("GRID DIS", frozenset({w}), 3),
    ]


def test_a_shared_tile_has_every_instances_dots() -> None:
    """Instances with their own severity (0.14) share a tile showing all of them."""
    shared_tile = AlertTile("leak", "LEAK")
    leak = tuple(
        replace(alert(f"leak.{i}", "S", s, "LEAK"), tile=shared_tile)
        for i, s in (("kit", W), ("dry", C))
    )
    shared = AlertView(leak, {"S": System("S", "S")}, {}).tiles("S", {})
    assert [t.look.dots for t in shared] == [frozenset({1, 2})]


def test_a_plus_n_tile_shows_the_worst_it_counts() -> None:
    svg = render()
    more = re.search(r'<g class="attn" data-ack="(m\d )+m\d">(.*?)</g>', svg)
    assert more is not None and ">+" in more.group(2)
    assert more.group(2).count("<circle") == 2  # the advisory and caution slots
    assert more.group(2).count('fill="none"') == 0  # the worst counted is a caution


def test_cleared_reads_clr_rotated_in_the_right_column() -> None:
    svg = render()
    assert re.search(r'transform="rotate\(-90 [\d.]+ [\d.]+\)"[^>]*>CLR<', svg)


def test_dots_off() -> None:
    assert "<circle" not in render(dots=False)
    assert {t.look.dots for t in view(False).tiles("ONE", {})} == {frozenset()}


def test_label_lines() -> None:
    assert tile_lines("LEAK") == ["LEAK"]
    assert tile_lines("GRID DIS") == ["GRID", "DIS"]
    assert tile_lines("HI CO LVL") == ["HI CO", "LVL"]  # the split leaving the shortest line
    assert tile_lines("LEAK\nKTCH") == ["LEAK", "KTCH"]  # as given
    assert tile_lines("HUMIDITY") is None  # no space to wrap at
    assert tile_lines("A B C D E F G H I J K") is None  # more than two lines
    assert tile_lines("UNSHED\nMAIN") == ["UNSHED", "MAIN"]


def test_tiles_are_108_wide() -> None:
    assert len(re.findall(r'<rect x="[\d.]+" y="[\d.]+" width="108" height="48"', render())) > 6
    assert LCD.font_size * 0.6 * 7 <= 108 - 2 * 19  # seven characters between the columns


def test_band_and_panel_tiles_are_styled_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Today both match; going back to 96-wide band tiles without dots, CLR in the
    corner, takes one line."""
    import mfdhome.render.annunciator as annunciator
    from mfdhome.layout.anchors import Box
    from mfdhome.symbols.tile import ClearedMark, TileStyle

    narrow = TileStyle(96.0, dots=False, cleared=ClearedMark.CORNER)
    monkeypatch.setattr(annunciator, "BAND_TILE", narrow)
    drawn, _ = annunciator.band(Box(0, 0, 1000, 140), ("ONE",), view(), {}, LCD)
    assert re.findall(r'width="(\d+)" height="48"', drawn) == ["96"] * 6  # 9 slots: all fit
    assert "<circle" not in drawn
    assert 'dominant-baseline="hanging"' in drawn and "rotate(" not in drawn  # corner CLR
    panel = render()  # the alerts page keeps its own
    assert 'width="108" height="48"' in panel and "<circle" in panel and "rotate(" in panel


@pytest.mark.parametrize("dots", [{0}, {1}, {2}, {1, 2}, {0, 1, 2}])
def test_each_severity_has_its_dot_slot(dots: set[int]) -> None:
    """Advisory at the bottom, caution in the middle, warning at the top (0.13.1), so
    a lone dot reads as its severity by where it sits."""
    from mfdhome.model import Status
    from mfdhome.symbols.tile import DOT_STEP, TileLook, tile, tile_box

    drawn = tile(0, 0, "X", TileLook(Status.ACTIVE, dots=frozenset(dots), filled=3), LCD)
    cy = tile_box(0, 0).cy
    ys = sorted(float(y) for y in re.findall(r'<circle[^>]* cy="([\d.-]+)"', drawn))
    slots = [cy + DOT_STEP, cy, cy - DOT_STEP]  # advisory, caution, warning
    assert ys == sorted(slots[i] for i in dots)
