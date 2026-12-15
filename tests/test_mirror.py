"""``mirror: true``: a symbol reversed, along its conductor for two-terminal symbols."""

import re

import pytest
from syrupy.assertion import SnapshotAssertion

from mfdhome.layout import Port
from mfdhome.layout.anchors import Box
from mfdhome.model import (
    EntityRef,
    Orientation,
    SymbolElement,
    snapshot_from_ha_states,
)
from mfdhome.render import render_element, render_page
from mfdhome.symbols import get_symbol
from mfdhome.symbols.geometry import element_box, find_port
from mfdhome.symbols.registry import REGISTRY, SymbolSpec, mirrorable
from mfdhome.themes import EINK_MONO, LCD, Target, Theme
from tests.support import config_page, ha_state

LEFT, RIGHT, UP, DOWN = (-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0)
H, V = Orientation.HORIZONTAL, Orientation.VERTICAL

#: Types with one-sided ports or glyphs, which take ``mirror``.
MIRRORABLE = {
    *("furnace", "air_handler", "condenser", "humidifier", "water_heater", "tank"),
    *("generator", "combiner", "transfer_switch", "breaker", "smart_breaker"),
    *("ball_valve", "globe_valve", "damper", "check_valve", "backflow_preventer", "prv"),
    *("pump", "electric_meter", "water_meter", "gas_meter", "router", "outlet"),
}


def element(type_name: str, orientation: Orientation = H, **params: object) -> SymbolElement:
    spec = get_symbol(type_name)
    return SymbolElement(
        "s", type_name, (100, 100), orientation=orientation, params=spec.params(params)
    )


def port(type_name: str, name: str, orientation: Orientation = H, **params: object) -> Port:
    return find_port(element(type_name, orientation, **params), name)


def draw(type_name: str, orientation: Orientation = H, **params: object) -> str:
    snapshot = snapshot_from_ha_states([ha_state("sensor.s", "on")])
    spec = get_symbol(type_name)
    bind = {c: EntityRef("sensor.s") for c in spec.required}
    el = SymbolElement(
        "s", type_name, (100, 100), orientation=orientation, bind=bind, params=spec.params(params)
    )
    return render_element(el, snapshot, LCD)


@pytest.mark.parametrize("type_name", sorted(REGISTRY))
def test_which_types_mirror(type_name: str) -> None:
    spec = get_symbol(type_name)
    if type_name in MIRRORABLE:
        assert spec.params({"mirror": True})["mirror"] is True
        with pytest.raises(ValueError, match="'mirror' must be true or false"):
            spec.params({"mirror": "yes"})
    else:
        with pytest.raises(ValueError, match="unknown parameter 'mirror'"):
            spec.params({"mirror": True})


def across(p: Port) -> Port:
    """``p`` reflected left to right through (100, 100)."""
    assert p.direction is not None
    return Port((200 - p.point[0], p.point[1]), (0.0 - p.direction[0], p.direction[1]))


def down(p: Port) -> Port:
    """``p`` reflected top to bottom through (100, 100)."""
    assert p.direction is not None
    return Port((p.point[0], 200 - p.point[1]), (p.direction[0], 0.0 - p.direction[1]))


class TestTwoTerminal:
    def test_horizontal_runs_right_to_left(self) -> None:
        for type_name, name in (("check_valve", "in"), ("transfer_switch", "grid")):
            assert port(type_name, name, mirror=True) == across(port(type_name, name))
            assert port(type_name, name, mirror=True).direction == RIGHT
        assert port("generator", "out", mirror=True) == Port((80, 100), LEFT)

    def test_vertical_runs_bottom_to_top(self) -> None:
        for name in ("in", "out"):
            assert port("check_valve", name, V, mirror=True) == down(port("check_valve", name, V))
        assert port("check_valve", "in", V, mirror=True).direction == DOWN
        assert port("generator", "out", V, mirror=True) == Port((100, 80), UP)

    def test_combiner_inputs_move_to_the_other_side(self) -> None:
        assert port("combiner", "in1", mirror=True) == across(port("combiner", "in1"))
        assert port("combiner", "in1", V, mirror=True) == down(port("combiner", "in1", V))
        assert port("combiner", "in1", V, mirror=True).direction == DOWN

    @pytest.mark.parametrize(
        "type_name", ["check_valve", "backflow_preventer", "pump", "combiner", "ball_valve"]
    )
    def test_the_glyph_flips_about_the_center(self, type_name: str) -> None:
        plain = draw(type_name)
        assert 'transform="matrix(-1 0 0 1 200 0)"' in draw(type_name, mirror=True)
        assert 'transform="matrix(1 0 0 -1 0 200)"' in draw(type_name, V, mirror=True)
        assert "matrix(" not in plain

    def test_meters_keep_their_label_upright(self) -> None:
        assert port("electric_meter", "in", mirror=True) == across(port("electric_meter", "in"))
        assert draw("electric_meter", mirror=True) == draw("electric_meter")
        assert draw("gas_meter", V, mirror=True) == draw("gas_meter", V)


class TestSides:
    def test_water_heater(self) -> None:
        for name in ("cold", "hot", "gas"):
            assert port("water_heater", name, mirror=True) == across(port("water_heater", name))
        assert port("water_heater", "gas", mirror=True).direction == RIGHT
        assert "matrix(-1 0 0 1 200 0)" in draw("water_heater", mirror=True)

    def test_a_side_symbol_ignores_orientation(self) -> None:
        # Not two-terminal: mirror is always left to right.
        assert port("water_heater", "gas", V, mirror=True) == port(
            "water_heater", "gas", mirror=True
        )

    def test_tank_swaps_its_ports_and_keeps_its_tag(self) -> None:
        assert port("tank", "in", mirror=True) == across(port("tank", "in"))
        assert port("tank", "in", connections="sides", mirror=True).direction == RIGHT
        assert draw("tank", tag="SOFT", mirror=True) == draw("tank", tag="SOFT")


class TestRouter:
    def test_ports_swap_sides(self) -> None:
        params: dict[str, object] = {"lan": [1, 2], "wan": 3, "mirror": True}
        for name in ("wan", "lan1", "lan2"):
            assert port("router", name, **params) == across(port("router", name, lan=[1, 2], wan=3))
        assert port("router", "wan", **params).direction == RIGHT

    def test_numbers_stay_upright_beside_their_sockets(self) -> None:
        svg = draw("router", lan=[1, 2], wan=3, mirror=True)
        assert "matrix(" not in svg
        plain = draw("router", lan=[1, 2], wan=3)
        x = {m[1]: float(m[0]) for m in re.findall(r'<text x="([\d.]+)"[^>]*>(\d)<', plain)}
        xm = {m[1]: float(m[0]) for m in re.findall(r'<text x="([\d.]+)"[^>]*>(\d)<', svg)}
        assert xm == {n: 200 - v for n, v in x.items()}


def test_an_off_center_box_is_reflected() -> None:
    def box(at: tuple[float, float], _orientation: Orientation) -> Box:
        return Box(at[0] - 10, at[1] - 40, at[0] + 30, at[1] + 10)

    spec = mirrorable(
        SymbolSpec(type="t", channels=(), primary="", box=box, draw=lambda _i, _t: ""),
        glyph=False,
        along=True,
    )
    assert spec.bounds((100, 100), H, {"mirror": True}) == Box(70, 60, 110, 110)
    assert spec.bounds((100, 100), V, {"mirror": True}) == Box(90, 90, 130, 140)


def test_element_box_follows() -> None:
    plain = element_box(element("router", lan=[1], wan=2))
    assert element_box(element("router", lan=[1], wan=2, mirror=True)) == plain


STATES = snapshot_from_ha_states(
    [
        ha_state("sensor.pump", "on"),
        ha_state("sensor.grid", "on"),
        ha_state("valve.main_shutoff", "opening"),
    ]
)


@pytest.mark.parametrize("theme", [LCD, EINK_MONO], ids=lambda t: t.name)
def test_mirror_snapshot(theme: Theme, svg_snapshot: SnapshotAssertion) -> None:
    svg = render_page(config_page("mirror"), STATES, theme, Target("t", 1200, 700))
    assert set(re.findall(r"#[0-9a-fA-F]{6}", svg)) <= theme.palette()
    assert svg == svg_snapshot
