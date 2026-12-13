"""Symbol-level rendering tests."""

import math
import re

from mfdhome.model import LineDraw, Orientation, Status
from mfdhome.symbols import Flow, battery, breaker, line, svg
from mfdhome.symbols.line import LineParts
from mfdhome.symbols.style import text_at
from mfdhome.symbols.svg import element, fmt, text
from mfdhome.themes import EINK_MONO, LCD

GRAY = LCD.color(Status.UNAVAILABLE)


def test_fmt_is_stable() -> None:
    assert [fmt(v) for v in (1.0, 1.5, 1.234, -0.001, 0)] == ["1", "1.5", "1.23", "0", "0"]


def test_element_escapes_and_drops_none() -> None:
    assert element("text", {"x": 1, "id": None}, [text("a<b")]) == '<text x="1">a&lt;b</text>'


def test_shape_helpers_put_geometry_first() -> None:
    assert svg.rect(1, 2, 3, 4, {"rx": 1}) == '<rect x="1" y="2" width="3" height="4" rx="1"/>'
    assert svg.line(0, 0, 5, 5) == '<line x1="0" y1="0" x2="5" y2="5"/>'
    assert svg.circle(1, 1, 2, {"fill": "none"}) == '<circle cx="1" cy="1" r="2" fill="none"/>'
    assert svg.polygon([(0, 0), (1, 0)]) == '<polygon points="0,0 1,0"/>'
    assert svg.polyline([(0, 0), (1, 1)]) == '<polyline points="0,0 1,1"/>'
    assert text_at(5, 6, "A&B", LCD, 10, "#fff", anchor="end") == (
        '<text x="5" y="6" text-anchor="end" dominant-baseline="middle"'
        f' font-family="{LCD.font_family}" font-size="10" fill="#fff">A&amp;B</text>'
    )


def test_unavailable_symbols_are_gray_and_dotted() -> None:
    fragments = [
        line(((0, 0), (100, 0)), Status.UNAVAILABLE, None, LCD, draw=LineDraw.PLAIN).body,
        battery(0, 0, None, Status.UNAVAILABLE, LCD),
        breaker(0, 0, None, Status.UNAVAILABLE, Orientation.HORIZONTAL, LCD),
    ]
    for fragment in fragments:
        assert f'stroke-dasharray="{LCD.unavailable_dots}" stroke-linecap="round"' in fragment
        assert set(re.findall(r"#[0-9a-f]{6}", fragment)) == {GRAY}


def test_degenerate_line_renders_nothing() -> None:
    empty = LineParts("", "", "", 0.0)
    assert line(((0, 0),), Status.NORMAL, None, LCD, draw=LineDraw.PLAIN) == empty


def test_battery_fill_is_clamped() -> None:
    full = battery(0, 0, 1.0, Status.NORMAL, LCD)
    over = battery(0, 0, 1.4, Status.NORMAL, LCD)
    assert full == over


def test_breaker_open_vs_closed_and_vertical() -> None:
    closed = breaker(0, 0, True, Status.NORMAL, Orientation.HORIZONTAL, LCD)
    opened = breaker(0, 0, False, Status.CAUTION, Orientation.HORIZONTAL, LCD)
    assert 'x2="20" y2="0"' in closed
    assert 'y2="-24"' in opened
    vertical = breaker(5, 5, True, Status.NORMAL, Orientation.VERTICAL, LCD)
    assert 'transform="rotate(90 5 5)"' in vertical


class TestCasing:
    def test_cased_line_has_shell_and_hollow(self) -> None:
        parts = line(((0, 0), (100, 0)), Status.NORMAL, None, LCD, draw=LineDraw.CASED)
        assert f'stroke="{LCD.color(Status.NORMAL)}" stroke-width="10"' in parts.casing
        assert f'stroke="{LCD.background}" stroke-width="6"' in parts.bore
        assert parts.half_width == 5

    def test_uncased_line_is_solid(self) -> None:
        parts = line(((0, 0), (100, 0)), Status.NORMAL, None, LCD, draw=LineDraw.PLAIN)
        assert parts.casing == ""
        assert f'stroke-width="{LCD.line_width:g}"' in parts.body

    def test_cased_unavailable_walls_are_rows_of_square_dots(self) -> None:
        # Not round dots as wide as the pipe: the hollow left half-circles of them.
        parts = line(((0, 0), (100, 0)), Status.UNAVAILABLE, None, LCD, draw=LineDraw.CASED)
        walls = re.findall(r"<line [^>]*>", parts.casing)
        assert [re.search(r'y1="([-\d.]+)"', w)[1] for w in walls] == ["4", "-4"]
        for wall in walls:
            assert 'stroke-width="2" stroke-dasharray="0 5.88" stroke-linecap="square"' in wall

    def test_cased_unavailable_wall_dots_land_on_every_corner_and_end(self) -> None:
        pts = ((0, 0), (100, 0), (100, 50), (37, 50))
        parts = line(pts, Status.UNAVAILABLE, None, LCD, draw=LineDraw.CASED)
        walls = re.findall(
            r'x1="([-\d.]+)" y1="([-\d.]+)" x2="([-\d.]+)" y2="([-\d.]+)"'
            r'.*?stroke-dasharray="0 ([\d.]+)"',
            parts.casing,
        )
        assert len(walls) == 6  # two walls, three segments each
        for *ends, step in walls:
            x1, y1, x2, y2 = map(float, ends)
            dots = math.dist((x1, y1), (x2, y2)) / float(step)
            assert abs(dots - round(dots)) < 0.05


class TestSeverityPatterns:
    def test_caution_dashes_the_core_not_the_walls(self) -> None:
        for flow in (None, Flow.FORWARD):  # shown whether or not power flows
            parts = line(((0, 0), (100, 0)), Status.CAUTION, flow, LCD, draw=LineDraw.CASED)
            assert "stroke-dasharray" not in parts.casing  # solid walls
            assert 'stroke-width="4" stroke-dasharray="15 10"' in parts.body

    def test_caution_dashes_an_uncased_line(self) -> None:
        parts = line(((0, 0), (100, 0)), Status.CAUTION, None, LCD, draw=LineDraw.PLAIN)
        # Long dashes: a dash barely longer than the line is wide reads as dots.
        assert 'stroke-dasharray="12 6"' in parts.body

    def test_warning_hatches_the_hollow_and_forces_casing(self) -> None:
        parts = line(
            ((0, 0), (100, 0)), Status.WARNING, None, LCD, draw=LineDraw.PLAIN, line_id="g"
        )
        assert parts.casing  # casing forced on so the stripes have room
        assert '<pattern id="hatch-g-0"' in parts.bore
        assert 'stroke="url(#hatch-g-0)" stroke-width="6"' in parts.bore

    def test_hatch_rotates_per_segment(self) -> None:
        pts = ((0, 0), (100, 0), (100, 100), (200, 200))
        body = line(pts, Status.WARNING, None, LCD, draw=LineDraw.CASED, line_id="g").bore
        rotations = re.findall(r'patternTransform="rotate\(([-0-9.]+)\)"', body)
        assert rotations == ["45", "135", "90"]  # always 45 degrees off each segment

    def test_patterns_distinct_on_eink(self) -> None:
        bodies = {
            s: "".join((p.casing, p.bore, p.body))
            for s in Status
            for p in [line(((0, 0), (100, 0)), s, None, EINK_MONO, draw=LineDraw.CASED)]
        }
        assert (
            len(
                {
                    bodies[s]
                    for s in (Status.NORMAL, Status.CAUTION, Status.WARNING, Status.UNAVAILABLE)
                }
            )
            == 4
        )

    def test_lines_ignore_status_weight(self) -> None:
        normal = line(((0, 0), (100, 0)), Status.NORMAL, None, EINK_MONO, draw=LineDraw.CASED)
        warning = line(((0, 0), (100, 0)), Status.WARNING, None, EINK_MONO, draw=LineDraw.CASED)
        assert 'stroke-width="10"' in normal.casing and 'stroke-width="10"' in warning.casing


class TestCore:
    PTS = ((0.0, 0.0), (100.0, 0.0))

    def test_flowing_pipe_has_solid_core(self) -> None:
        body = line(self.PTS, Status.ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.CASED).body
        blue = LCD.color(Status.ACTIVE)
        # walls 2, hollow 6, core inset 1 on each side -> 4
        assert f'stroke="{blue}" stroke-width="4"' in body

    def test_idle_pipe_is_blank(self) -> None:
        parts = line(self.PTS, Status.NORMAL, None, LCD, draw=LineDraw.CASED)
        assert parts.bore.count("<polyline") == 1 and parts.body == ""  # hollow, no core

    def test_caution_keeps_core_warning_keeps_hatch(self) -> None:
        caution = line(self.PTS, Status.CAUTION, Flow.FORWARD, LCD, draw=LineDraw.CASED).body
        yellow = LCD.color(Status.CAUTION)
        assert f'stroke="{yellow}" stroke-width="4" stroke-dasharray="15 10"' in caution
        warning = line(self.PTS, Status.WARNING, Flow.FORWARD, LCD, draw=LineDraw.CASED)
        assert "url(#hatch" in warning.bore and 'stroke-width="4"' not in warning.body

    def test_uncased_line_has_no_core(self) -> None:
        body = line(self.PTS, Status.ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.PLAIN).body
        assert body.count("<polyline") == 1
