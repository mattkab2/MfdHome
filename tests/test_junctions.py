"""Junctions: dots where three or more lines meet, or none (``style: {junctions: none}``),
with pipes joining cleanly either way."""

import textwrap
from pathlib import Path

import pytest
from syrupy.assertion import SnapshotAssertion

from mfdhome.config import ConfigError, load_defs, load_page
from mfdhome.model import NodeElement, Page, snapshot_from_ha_states
from mfdhome.render import render_page
from mfdhome.themes import LCD, THEMES, Target
from tests.support import ha_state

#: A tee (flowing in, idle out, a caution branch) and a cross (a warning,
#: a line with no data, two flowing).
JOINTS = """\
- {id: tee, type: node, at: [150, 100]}
- {id: main_in, type: line, from: [40, 100], to: tee, bind: {rate: sensor.main}, flow: true}
- {id: main_out, type: line, from: tee, to: [260, 100], bind: {rate: sensor.idle}, flow: true}
- {id: branch, type: line, from: tee, to: [150, 200], bind: {rate: sensor.branch}, flow: true,
   status: {rules: [{level: caution, when: [{entity: sensor.branch, gt: 50}]}]}}
- {id: cross, type: node, at: [400, 100]}
- {id: west, type: line, from: [300, 100], to: cross, bind: {rate: sensor.main}, flow: true,
   status: {rules: [{level: warning, when: [{entity: sensor.main, gt: 0}]}]}}
- {id: north, type: line, from: [400, 20], to: cross, bind: {rate: sensor.gone}, flow: true}
- {id: east, type: line, from: cross, to: [500, 100], bind: {rate: sensor.main}, flow: true}
- {id: south, type: line, from: cross, to: [400, 200], bind: {rate: sensor.main}, flow: true}
"""
STATE = snapshot_from_ha_states(
    [
        ha_state("sensor.main", "900", unit_of_measurement="W", state_class="measurement"),
        ha_state("sensor.branch", "60", unit_of_measurement="W", state_class="measurement"),
        ha_state("sensor.idle", "0", unit_of_measurement="W", state_class="measurement"),
    ]
)


def load(tmp_path: Path, style: str = "") -> Page:
    (tmp_path / "defs.yaml").write_text(style)
    page = tmp_path / "p.yaml"
    head = "page: p\ntitle: P\ncanvas: {width: 540, height: 260}\nelements:\n"
    page.write_text(head + textwrap.indent(JOINTS, "  "))
    return load_page(page, load_defs(tmp_path / "defs.yaml"))


@pytest.mark.parametrize("theme", sorted(THEMES))
@pytest.mark.parametrize("junctions", ["dot", "none"])
def test_joint_snapshot(
    tmp_path: Path, theme: str, junctions: str, svg_snapshot: SnapshotAssertion
) -> None:
    page = load(tmp_path, f"style: {{junctions: {junctions}}}\n")
    svg = render_page(page, STATE, THEMES[theme], Target("t", 540, 260))
    assert svg == svg_snapshot


def test_none_drops_every_dot_and_ring(tmp_path: Path) -> None:
    dotted = load(tmp_path)
    plain = load(tmp_path, "style: {junctions: none}\n")
    nodes = [e for e in plain.elements if isinstance(e, NodeElement)]
    assert nodes and not any(n.junction for n in nodes)
    assert all(n.lines for n in nodes)  # still attached: only the dot goes
    target = Target("t", 540, 260)
    assert "<circle" in render_page(dotted, {}, LCD, target)
    assert "<circle" not in render_page(plain, {}, LCD, target)


def test_every_bore_lies_between_the_casings_and_the_cores(tmp_path: Path) -> None:
    svg = render_page(load(tmp_path), STATE, LCD, Target("t", 540, 260))
    casings, bores = svg.index('<g id="casings">'), svg.index('<g id="bores">')
    assert casings < bores < svg.index('<g id="main_in">')
    assert svg.count('<g data-for="branch">') == 2  # its casing and its bore


def test_style_is_house_wide(tmp_path: Path) -> None:
    page = tmp_path / "p.yaml"
    body = "page: p\ntitle: P\ncanvas: {width: 100, height: 100}\n"
    page.write_text(body + "defs: {style: {junctions: none}}\nelements: []\n")
    with pytest.raises(ConfigError) as info:
        load_page(page)
    assert [i.message for i in info.value.issues] == ["style is house-wide: set it in defs.yaml"]
    (tmp_path / "defs.yaml").write_text("style: {junctions: hidden}\n")
    with pytest.raises(ConfigError, match="junctions"):
        load_defs(tmp_path / "defs.yaml")
