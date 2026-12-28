"""The states that redraw a panel: what a page shows besides measurements."""

from dataclasses import replace

import pytest

from mfdhome.model.state import EntityState, StateSnapshot
from mfdhome.render.page import PageStates, page_states
from tests.support import config_page, fixture_state


def _states(page: str, snapshot: StateSnapshot) -> PageStates:
    return page_states(config_page(page), snapshot)


def _with(snapshot: StateSnapshot, entity_id: str, state: str) -> StateSnapshot:
    old = snapshot.get(entity_id, EntityState(""))
    return {**snapshot, entity_id: replace(old, state=state)}


def _changed(before: PageStates, after: PageStates) -> tuple[set[str], set[str]]:
    """The ids of the glyphs and of the lines that differ."""
    glyphs = {b[0] for b, a in zip(before.glyphs, after.glyphs, strict=True) if a != b}
    lines = {b[0] for b, a in zip(before.lines, after.lines, strict=True) if a != b}
    return glyphs, lines


def test_a_door_is_a_glyph_state() -> None:
    closed = _with({}, "binary_sensor.front_door", "off")
    opened = _with({}, "binary_sensor.front_door", "on")
    glyphs, lines = _changed(_states("security", closed), _states("security", opened))
    assert glyphs == {"front_door"} and not lines
    gone = _states("security", _with({}, "binary_sensor.front_door", "unavailable"))
    assert "front_door" in _changed(_states("security", closed), gone)[0]


def test_measurements_are_not_states_until_a_status_changes() -> None:
    house = fixture_state("electrical_normal")
    high = _states("electrical", _with(house, "sensor.battery_soc", "88"))
    assert _states("electrical", _with(house, "sensor.battery_soc", "87")) == high
    low = _states("electrical", _with(house, "sensor.battery_soc", "3"))
    assert "battery" in _changed(high, low)[0]


def test_a_number_in_a_state_channel_is_a_measurement() -> None:
    ten = _states("security", _with({}, "binary_sensor.front_door", "10"))
    assert _states("security", _with({}, "binary_sensor.front_door", "11")) == ten


def test_a_flow_that_reverses_is_a_line_state() -> None:
    house = fixture_state("electrical_normal")
    charging = _states("electrical", _with(house, "sensor.battery_power", "1500"))
    more = _states("electrical", _with(house, "sensor.battery_power", "1600"))
    discharging = _states("electrical", _with(house, "sensor.battery_power", "-1500"))
    assert more == charging
    glyphs, lines = _changed(charging, discharging)
    assert lines and not glyphs


@pytest.mark.parametrize("page", ["status", "hvac", "network", "water", "catalog"])
def test_every_page_has_states_without_data(page: str) -> None:
    assert _states(page, {}) == _states(page, {})
