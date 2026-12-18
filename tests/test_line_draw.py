"""How lines are drawn: hollow pipes by default, ``draw: plain`` and ``draw: wavy``."""

import re
import textwrap
from pathlib import Path

import pytest

from mfdhome.config import ConfigError, Defs, load_page
from mfdhome.model import LineDraw, LineElement, Status
from mfdhome.render import render_element
from mfdhome.symbols.line import WAVE_AMPLITUDE, WAVE_LEAD, Flow, _wave_runs, line
from mfdhome.themes import LCD, MIRROR

FLAT = ((0.0, 0.0), (100.0, 0.0))


def polyline_points(svg: str) -> list[list[tuple[float, float]]]:
    return [
        [(float(x), float(y)) for x, y in (p.split(",") for p in pts.split())]
        for pts in re.findall(r'<polyline points="([^"]+)"', svg)
    ]


def test_cased_by_default_with_the_casing_underneath() -> None:
    svg = render_element(LineElement("l", FLAT), {}, LCD)
    assert svg.startswith('<g data-for="l"><polyline')
    assert f'stroke-width="{LCD.casing_width:g}"' in svg and '<g id="l"/>' in svg


def test_plain_line_is_one_stroke_at_the_theme_width() -> None:
    for theme in (LCD, MIRROR):
        svg = render_element(LineElement("l", FLAT, draw=LineDraw.PLAIN), {}, theme)
        assert "data-for" not in svg and svg.count("<polyline") == 1
        assert f'stroke-width="{theme.line_width:g}"' in svg


class TestWave:
    def test_straight_leads_then_whole_half_waves(self) -> None:
        (run,) = _wave_runs(FLAT)
        assert run[:2] == [(0.0, 0.0), (WAVE_LEAD, 0.0)]
        assert run[-2:] == [(100 - WAVE_LEAD, 0.0), (100.0, 0.0)]
        assert all(0 <= x <= 100 for x, _ in run)
        assert max(abs(y) for _, y in run) == pytest.approx(WAVE_AMPLITUDE)

    def test_crosses_the_route_at_every_bend(self) -> None:
        runs = _wave_runs(((0.0, 0.0), (100.0, 0.0), (100.0, 100.0)))
        assert runs[0][-1] == (100.0, 0.0) == runs[1][0]
        assert all(x == pytest.approx(100.0, abs=WAVE_AMPLITUDE + 1e-9) for x, _ in runs[1])

    def test_a_segment_too_short_for_a_half_wave_stays_straight(self) -> None:
        assert _wave_runs(((0.0, 0.0), (10.0, 0.0))) == [[(0.0, 0.0), (10.0, 0.0)]]


class TestWavyLine:
    def test_one_plain_stroke_along_the_wave(self) -> None:
        for theme in (LCD, MIRROR):
            svg = render_element(LineElement("l", FLAT, draw=LineDraw.WAVY), {}, theme)
            assert "data-for" not in svg
            (pts,) = polyline_points(svg)
            assert len(pts) > 20 and max(abs(y) for _, y in pts) == pytest.approx(WAVE_AMPLITUDE)
            assert f'stroke-width="{theme.line_width:g}"' in svg

    def test_labels_and_arrows_clear_the_crests(self) -> None:
        parts = line(FLAT, Status.ACTIVE, Flow.FORWARD, LCD, LineDraw.WAVY)
        assert parts.half_width == LCD.line_width / 2 + WAVE_AMPLITUDE
        head = re.search(r'<polygon points="([^"]+)"', parts.body)
        assert head is not None
        ys = [abs(float(p.split(",")[1])) for p in head.group(1).split()]
        assert min(ys) > parts.half_width

    def test_status_patterns_follow_the_wave(self) -> None:
        caution = line(FLAT, Status.CAUTION, None, LCD, LineDraw.WAVY).body
        unavailable = line(FLAT, Status.UNAVAILABLE, None, LCD, LineDraw.WAVY).body
        for body in (caution, unavailable):
            assert "stroke-dasharray" in body and len(polyline_points(body)[0]) > 20

    def test_warning_is_a_hatched_wavy_pipe(self) -> None:
        bent = ((0.0, 0.0), (100.0, 0.0), (100.0, 100.0))
        parts = line(bent, Status.WARNING, None, LCD, LineDraw.WAVY, line_id="w")
        (shell,) = polyline_points(parts.casing)
        assert len(shell) > 20
        assert f'stroke-width="{LCD.casing_width:g}"' in parts.casing
        # One hatch pattern per segment, each stroking that segment's wave.
        assert parts.bore.count("<pattern") == 2
        assert parts.bore.count('<polyline points="') == 2 and "url(#hatch-w-1)" in parts.bore
        assert parts.half_width == LCD.casing_width / 2 + WAVE_AMPLITUDE


def write_page(tmp_path: Path, *lines: str) -> Path:
    page = tmp_path / "p.yaml"
    page.write_text(
        textwrap.dedent(
            """\
            title: P
            canvas: {width: 10, height: 10}
            elements:
            """
        )
        + "".join(f"  - {line}\n" for line in lines)
    )
    return page


def test_config(tmp_path: Path) -> None:
    page = write_page(
        tmp_path,
        "{id: a, type: line, from: [0, 0], to: [1, 0]}",
        "{id: b, type: line, from: [0, 0], to: [1, 0], draw: plain}",
        "{id: c, type: line, from: [0, 0], to: [1, 0], draw: wavy}",
        "{id: d, type: line, from: [0, 0], to: [1, 0], draw: cased}",
    )
    draws = [e.draw for e in load_page(page, Defs()).elements if isinstance(e, LineElement)]
    assert draws == [LineDraw.CASED, LineDraw.PLAIN, LineDraw.WAVY, LineDraw.CASED]


def test_config_rejects_styles_and_the_old_casing_key(tmp_path: Path) -> None:
    page = write_page(
        tmp_path,
        "{id: a, type: line, from: [0, 0], to: [1, 0], casing: false}",
        "{id: b, type: line, from: [0, 0], to: [1, 0], draw: dashed}",
        "{id: c, type: line, from: [0, 0], to: [1, 0], style: bus}",
        "{id: d, type: line, from: [0, 0], to: [1, 0], weight: 2}",
        "{id: e, type: line, from: [0, 0], to: [1, 0], color: red}",
    )
    with pytest.raises(ConfigError) as info:
        load_page(page, Defs())
    msgs = "\n".join(f"{i.loc}: {i.message}" for i in info.value.issues)
    assert "'casing: false' is 'draw: plain'" in msgs
    assert "elements[1].draw" in msgs
    for i, key in ((2, "style"), (3, "weight"), (4, "color")):
        assert any(
            m.startswith(f"elements[{i}].{key}: unknown key {key!r}") for m in msgs.splitlines()
        )
