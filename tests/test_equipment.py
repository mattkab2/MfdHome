"""House equipment: generator, EV charger, humidifier and appliance symbols."""

import re

import pytest
from syrupy.assertion import SnapshotAssertion

from mfdhome.layout import Port
from mfdhome.model import EntityRef, Status, SymbolElement, snapshot_from_ha_states
from mfdhome.render import render_element, render_page
from mfdhome.render.panels import GRAY16
from mfdhome.render.raster import rasterize
from mfdhome.symbols import get_symbol
from mfdhome.symbols.geometry import find_port
from mfdhome.themes import EINK_COLOR, EINK_GRAY, EINK_MONO, LCD, MIRROR, Target, Theme
from tests.support import config_page, fixture_state, ha_state

TABLET = Target("tablet", 1280, 768)
GREEN = LCD.color(Status.NORMAL)


def element(type_name: str, params: dict[str, object] | None = None) -> SymbolElement:
    primary = get_symbol(type_name).primary
    return SymbolElement(
        "e",
        type_name,
        (100, 100),
        bind={primary: EntityRef("sensor.thing")},
        params=get_symbol(type_name).params(params or {}),
    )


def draw(type_name: str, state: str, params: dict[str, object] | None = None) -> str:
    snapshot = snapshot_from_ha_states([ha_state("sensor.thing", state)])
    return render_element(element(type_name, params), snapshot, LCD)


def fills(svg: str) -> int:
    """Filled glyphs (not text in the status color)."""
    return svg.count(f'fill="{GREEN}" stroke-linejoin')


@pytest.mark.parametrize(
    ("type_name", "on", "off"),
    [
        ("generator", "exercising", "standby"),
        ("humidifier", "humidifying", "idle"),
        ("appliance", "running", "off"),
        ("ev_charger", "Charging", "available"),
    ],
)
def test_glyph_fills_while_working(type_name: str, on: str, off: str) -> None:
    assert fills(draw(type_name, on)) == 1
    assert fills(draw(type_name, off)) == 0
    assert "stroke-dasharray" in draw(type_name, "unavailable")


def test_generator_wave_shows_on_its_fill() -> None:
    wave = draw("generator", "running").split("<path")[1]
    assert f'stroke="{LCD.background}"' in wave


def test_ev_charger_cable_while_plugged() -> None:
    def cable(state: str) -> bool:
        return '<line x1="100" y1="107" x2="100" y2="128"' in draw("ev_charger", state)

    assert cable("SuspendedEV") and cable("charging") and cable("on")
    assert not cable("available") and not cable("unavailable") and not cable("waiting")
    assert '<line x1="100" y1="107"' in draw("ev_charger", "waiting", {"plugged": ["waiting"]})


def test_appliance_threshold_reads_power() -> None:
    params = {"code": "DRY", "threshold": 10}
    assert fills(draw("appliance", "480", params)) == 1
    assert fills(draw("appliance", "3", params)) == 0
    assert ">DRY<" in draw("appliance", "3", params)


@pytest.mark.parametrize(
    ("params", "error"),
    [
        ({"code": "WASH"}, "up to 3 characters"),
        ({"threshold": "10 W"}, "'threshold' must be a number"),
        ({"threshold": 10, "running": ["on"]}, "not both"),
        ({"size": 2}, "unknown parameter 'size'"),
    ],
)
def test_appliance_params(params: dict[str, object], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        get_symbol("appliance").params(params)


def test_ports() -> None:
    def port(type_name: str, name: str) -> Port:
        return find_port(element(type_name), name)

    assert port("generator", "out") == Port((120, 100), (1.0, 0.0))
    assert port("ev_charger", "in") == Port((100, 72), (0.0, -1.0))
    assert port("humidifier", "water") == Port((100, 120), (0.0, 1.0))
    assert port("humidifier", "in") == Port((80, 100), (-1.0, 0.0))
    assert port("humidifier", "out") == Port((120, 100), (1.0, 0.0))


def scenario(name: str) -> dict[str, object]:
    return fixture_state("equipment") if name == "live" else {}


@pytest.mark.parametrize("theme", [LCD, MIRROR, EINK_MONO, EINK_COLOR], ids=lambda t: t.name)
@pytest.mark.parametrize("name", ["live", "no_data"])
def test_equipment_snapshot(name: str, theme: Theme, svg_snapshot: SnapshotAssertion) -> None:
    svg = render_page(config_page("equipment"), scenario(name), theme, TABLET)
    assert set(re.findall(r"#[0-9a-fA-F]{6}", svg)) <= theme.palette()
    assert svg == svg_snapshot


def test_equipment_png_snapshot(png_snapshot: SnapshotAssertion) -> None:
    svg = render_page(config_page("equipment"), scenario("live"), EINK_GRAY, Target("e", 1000, 600))
    assert rasterize(svg, GRAY16, EINK_GRAY.background) == png_snapshot
