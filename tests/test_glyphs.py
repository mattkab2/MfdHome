"""User-defined glyphs: defined in defs.yaml, used as a symbol type on any page."""

import re
import textwrap
from pathlib import Path

import pytest
from syrupy.assertion import SnapshotAssertion

from mfdhome.config import ConfigError, Defs, load_defs, load_page
from mfdhome.layout import Port
from mfdhome.model import Status, SymbolElement, snapshot_from_ha_states
from mfdhome.render import render_element
from mfdhome.symbols.geometry import element_box, find_port
from mfdhome.themes import EINK_COLOR, EINK_MONO, LCD, MIRROR, Theme
from tests.support import ha_state
from tests.test_config import errors, page_file

SUMP = """\
glyphs:
  sump:
    size: [40, 48]
    active: ["on", Running]
    channels: [power]
    ports: {out: [20, 0], drain: [40, 30]}
    shapes:
      - {path: "M 2 12 L 2 46 L 38 46 L 38 12", outline: true}
      - {line: [6, 24, 34, 24]}
      - {circle: [20, 36, 7], outline: true, fill: active}
      - {rect: [30, 2, 8, 6], radius: 2, when: [fault]}
      - {text: SP, at: [10, 6], scale: 0.5}
"""


def defs(tmp_path: Path, body: str = SUMP) -> Defs:
    path = tmp_path / "defs.yaml"
    path.write_text(textwrap.dedent(body))
    return load_defs(path)


def defs_errors(tmp_path: Path, body: str) -> list[str]:
    with pytest.raises(ConfigError) as info:
        defs(tmp_path, body)
    return [i.message for i in info.value.issues]


ELEMENT = """\
- id: pit
  type: sump
  at: [100, 100]
  bind: {state: switch.sump, power: sensor.sump_power}
  ports: {drain: {offset: 4}}
"""


def sump(tmp_path: Path) -> SymbolElement:
    page = load_page(page_file(tmp_path, ELEMENT), defs(tmp_path))
    [element] = page.elements
    assert isinstance(element, SymbolElement)
    return element


def draw(element: SymbolElement, state: str | None, theme: Theme = LCD) -> str:
    states = [] if state is None else [ha_state("switch.sump", state)]
    return render_element(element, snapshot_from_ha_states(states), theme)


class TestDefining:
    def test_resolved_from_defs(self, tmp_path: Path) -> None:
        glyph = defs(tmp_path).glyphs["sump"]
        assert glyph.size == (40, 48) and glyph.active == {"on", "running"}
        assert glyph.channels == ("power",)
        assert [s.kind for s in glyph.shapes] == ["path", "line", "circle", "rect", "text"]

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            ("pump", "'pump' is a built-in type"),
            ("{size: [40, 48], shapes: [{circle: [20, 44, 7]}]}", "circle reaches outside"),
            ("{size: [40, 48], shapes: [{rect: [0, 0, 40, 49]}]}", "rect reaches outside"),
            ("{size: [40, 48], ports: {a: [20, 20]}, shapes: [{line: [0, 0, 4, 4]}]}", "edge"),
            ("{size: [40, 48], ports: {a: [0, 0]}, shapes: [{line: [0, 0, 4, 4]}]}", "corner"),
            ("{size: [40, 48], shapes: [{line: [0, 0, 4, 4], circle: [4, 4, 2]}]}", "exactly one"),
            ("{size: [40, 48], shapes: [{text: HI}]}", "a text needs 'at'"),
            ("{size: [40, 48], shapes: [{path: '<script>'}]}", "should match pattern"),
            ("{size: [40, 48], shapes: [{line: [0, 0, 4, 4], fill: solid}]}", "no 'fill'"),
            ("{size: [40, 48], shapes: [{circle: [9, 9, 2], radius: 1}]}", "rounds a rect"),
            ("{size: [40, 48], channels: [state], shapes: [{line: [0, 0, 4, 4]}]}", "'state'"),
            ("{size: [0, 48], shapes: [{line: [0, 0, 4, 4]}]}", "greater than 0"),
        ],
    )
    def test_load_errors(self, tmp_path: Path, body: str, message: str) -> None:
        if body == "pump":
            body = "{size: [40, 48], shapes: [{line: [0, 0, 4, 4]}]}"
            text = f"glyphs:\n  pump: {body}\n"
        else:
            text = f"glyphs:\n  g: {body}\n"
        assert any(message in e for e in defs_errors(tmp_path, text)), defs_errors(tmp_path, text)

    def test_glyphs_are_house_wide(self, tmp_path: Path) -> None:
        defs_block = "defs:\n  glyphs: {g: {size: [4, 4], shapes: [{line: [0, 0, 4, 4]}]}}\n"
        found = errors(
            page_file(tmp_path, "- {id: t, type: text, at: [0, 0], text: T}\n", defs_block)
        )
        assert any("glyphs is house-wide" in e for e in found)


class TestUsing:
    def test_box_ports_and_offsets(self, tmp_path: Path) -> None:
        element = sump(tmp_path)
        box = element_box(element)
        assert box is not None and (box.left, box.top, box.right, box.bottom) == (80, 76, 120, 124)
        assert find_port(element, "out") == Port((100, 76), (0.0, -1.0))
        assert find_port(element, "drain") == Port((120, 110), (1.0, 0.0))  # 106, offset 4
        assert element.bind.keys() == {"state", "power"}

    def test_unknown_types_list_the_glyphs(self, tmp_path: Path) -> None:
        body = "- {id: x, type: sumpp, at: [0, 0]}\n"
        assert any(
            "sump" in e and "unknown type" in e
            for e in errors(page_file(tmp_path, body), defs(tmp_path))
        )

    @pytest.mark.parametrize(
        ("body", "message"),
        [
            ("- {id: x, type: sump, at: [0, 0], params: {mirror: true}}\n", "takes no params"),
            ("- {id: x, type: sump, at: [0, 0], bind: {flow: sensor.f}}\n", "flow"),
        ],
    )
    def test_element_errors(self, tmp_path: Path, body: str, message: str) -> None:
        assert any(message in e for e in errors(page_file(tmp_path, body), defs(tmp_path)))


class TestDrawing:
    def test_active_fills_and_when_shows(self, tmp_path: Path) -> None:
        element = sump(tmp_path)
        green = LCD.color(Status.NORMAL)
        running, off, fault = draw(element, "Running"), draw(element, "off"), draw(element, "fault")
        assert f'<circle cx="20" cy="36" r="7" fill="{green}"' in running
        assert '<circle cx="20" cy="36" r="7" fill="none"' in off
        assert "<rect" not in off and 'rx="2"' in fault
        assert 'transform="translate(80 76)"' in off
        assert ">SP</text>" in off

    def test_no_data_is_dotted_and_hides_state_shapes(self, tmp_path: Path) -> None:
        svg = draw(sump(tmp_path), None)
        assert LCD.color(Status.UNAVAILABLE) in svg and "stroke-dasharray" in svg
        assert "<rect" not in svg

    def test_only_outlines_take_the_status_weight(self, tmp_path: Path) -> None:
        body = ELEMENT + '  status: {map: {"off": warning}}\n'
        [element] = load_page(page_file(tmp_path, body), defs(tmp_path)).elements
        assert isinstance(element, SymbolElement)
        svg = draw(element, "off", EINK_MONO)
        width = EINK_MONO.symbol_stroke_width
        [line] = re.findall(r"<line [^>]*>", svg)
        [path] = re.findall(r"<path [^>]*>", svg)
        assert f'stroke-width="{width:g}"' in line
        assert f'stroke-width="{width * EINK_MONO.weight(Status.WARNING):g}"' in path
        assert EINK_MONO.weight(Status.WARNING) != 1


@pytest.mark.parametrize("theme", [LCD, MIRROR, EINK_MONO, EINK_COLOR], ids=lambda t: t.name)
@pytest.mark.parametrize("state", ["on", "off", None], ids=["on", "off", "no_data"])
def test_glyph_snapshot(
    tmp_path: Path, theme: Theme, state: str | None, svg_snapshot: SnapshotAssertion
) -> None:
    svg = draw(sump(tmp_path), state, theme)
    assert set(re.findall(r"#[0-9a-fA-F]{6}", svg)) <= theme.palette()
    assert svg == svg_snapshot
