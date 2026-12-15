"""``ports``: offsets that slide a port along its edge, on symbols and groups."""

from dataclasses import replace
from pathlib import Path

import pytest

from mfdhome.config import load_page
from mfdhome.layout import Port
from mfdhome.model import GroupElement, LineElement, Orientation, SymbolElement
from mfdhome.symbols import get_symbol
from mfdhome.symbols.geometry import element_box, find_port, port_key
from tests.test_config import errors, page_file

V = Orientation.VERTICAL


def symbol(
    type_name: str, orientation: Orientation = Orientation.HORIZONTAL, **params: object
) -> SymbolElement:
    spec = get_symbol(type_name)
    return SymbolElement(
        "s", type_name, (100, 100), orientation=orientation, params=spec.params(params)
    )


def moved(element: SymbolElement, port: str, offset: float) -> Port:
    return find_port(replace(element, ports={port_key(element, port): offset}), port)


class TestSliding:
    def test_side_edges_slide_down_and_top_edges_right(self) -> None:
        tank = symbol("tank")
        left, top = find_port(tank, "left"), find_port(tank, "top")
        assert moved(tank, "left", 6) == Port((left.point[0], 106), left.direction)
        assert moved(tank, "top", -4) == Port((96, top.point[1]), top.direction)

    def test_aliases_share_one_offset(self) -> None:
        tank = replace(symbol("tank"), ports={"center-left": 6.0})
        assert find_port(tank, "left") == find_port(tank, "center-left")
        assert find_port(tank, "left").point[1] == 106
        assert port_key(tank, "left") == "center-left"

    def test_named_ports_slide_across_their_direction(self) -> None:
        valve = symbol("ball_valve")
        inlet = find_port(valve, "in")
        assert moved(valve, "in", 3) == Port((inlet.point[0], 103), inlet.direction)
        vertical = symbol("ball_valve", V)
        top = find_port(vertical, "in")
        assert moved(vertical, "in", 3) == Port((103, top.point[1]), top.direction)

    def test_canvas_axes_on_a_mirrored_symbol(self) -> None:
        heater = symbol("water_heater", mirror=True)
        gas = find_port(heater, "gas")
        assert gas.direction == (1.0, 0.0)
        assert moved(heater, "gas", -5).point == (gas.point[0], gas.point[1] - 5)

    def test_the_edge_itself_is_allowed(self) -> None:
        tank = symbol("tank")
        box = element_box(tank)
        assert box is not None
        assert moved(tank, "left", box.bottom - 100).point[1] == box.bottom

    def test_off_the_edge_names_the_range(self) -> None:
        tank = symbol("tank")
        box = element_box(tank)
        assert box is not None
        low, high = box.top - 100, box.bottom - 100
        with pytest.raises(ValueError, match=f"use {low:g} to {high:g}"):
            moved(tank, "left", high + 1)

    def test_corners_have_no_edge(self) -> None:
        with pytest.raises(ValueError, match="no edge to slide along"):
            moved(symbol("tank"), "top-left", 2)

    def test_other_ports_are_unchanged(self) -> None:
        tank = symbol("tank")
        assert find_port(replace(tank, ports={"center-left": 6.0}), "right") == find_port(
            tank, "right"
        )


GROUP = """\
- id: floor
  type: group
  at: [100, 100]
  layout: {grid: {columns: 3, gap: [10, 0], padding: 10}}
  item_defaults: {type: sensor}
  items: [{id: a}, {id: b}, {id: c}]
  PORTS
- {id: drop, type: line, from: floor.bottom, to: [X, 300]}
"""


def test_a_group_port_moves_and_its_line_drops_straight(tmp_path: Path) -> None:
    page = load_page(page_file(tmp_path, GROUP.replace("PORTS", "").replace("X", "0")))
    group = next(e for e in page.elements if isinstance(e, GroupElement))
    middle = find_port(group, "bottom").point
    body = GROUP.replace("PORTS", "ports: {bottom: {offset: 20}}").replace("X", f"{middle[0] + 20}")
    page = load_page(page_file(tmp_path, body))
    line = next(e for e in page.elements if isinstance(e, LineElement))
    assert line.points == ((middle[0] + 20, middle[1]), (middle[0] + 20, 300))


@pytest.mark.parametrize(
    ("ports", "message"),
    [
        ("{nowhere: {offset: 2}}", "unknown port 'nowhere' on 'v'"),
        ("{top-left: {offset: 2}}", "has no edge to slide along"),
        ("{in: {offset: 50}}", "moves port 'in' off 'v'"),
        ("{left: {offset: 1}, center-left: {offset: 2}}", "port 'center-left' is given twice"),
        ("{in: {shift: 2}}", "shift"),
    ],
)
def test_bad_offsets_are_load_errors(tmp_path: Path, ports: str, message: str) -> None:
    body = (
        f"- {{id: v, type: ball_valve, at: [50, 50], bind: {{state: valve.v}}, ports: {ports}}}\n"
    )
    assert any(message in e for e in errors(page_file(tmp_path, body)))


def test_items_take_no_ports(tmp_path: Path) -> None:
    body = """\
    - id: floor
      type: group
      at: [0, 0]
      layout: {grid: {columns: 1}}
      items: [{id: a, type: sensor, ports: {left: {offset: 1}}}]
    """
    assert any("connect only through the group" in e for e in errors(page_file(tmp_path, body)))
