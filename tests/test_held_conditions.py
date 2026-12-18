"""Held conditions: named conditions with 'for' (a furnace blower's delays)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mfdhome.conditions.describe import expression
from mfdhome.conditions.hold import Held, HoldState, held_key, next_change, step_held
from mfdhome.conditions.model import AnyOf, Condition, HeldRef, Op
from mfdhome.config import ConfigError, load_config
from mfdhome.config.inventory import entity_uses
from mfdhome.model import snapshot_from_ha_states
from mfdhome.model.binding import EntityRef
from mfdhome.model.page import LineElement
from mfdhome.server.runtime import Runtime
from tests.support import ha_state

T0 = datetime(2026, 12, 18, 6, 0, tzinfo=UTC)
HEAT = AnyOf.single(Condition(EntityRef("climate.t", "hvac_action"), Op.EQ, "heating"))
BLOWER = {"blower": Held(HEAT, on=timedelta(seconds=45), off=timedelta(seconds=90))}


def action(value: str) -> dict[str, object]:
    return snapshot_from_ha_states([ha_state("climate.t", "heat", hvac_action=value)])


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


class TestStep:
    def test_a_new_condition_shows_its_raw_value(self) -> None:
        assert step_held(BLOWER, action("heating"), {}, T0) == {"blower": HoldState(True)}

    def test_on_and_off_delays(self) -> None:
        holds = step_held(BLOWER, action("idle"), {}, at(0))
        holds = step_held(BLOWER, action("heating"), holds, at(10))
        assert holds["blower"] == HoldState(False, at(10))
        assert next_change(BLOWER, holds) == at(55)
        assert not step_held(BLOWER, action("heating"), holds, at(54))["blower"].shown
        holds = step_held(BLOWER, action("heating"), holds, at(55))
        assert holds["blower"] == HoldState(True)
        assert next_change(BLOWER, holds) is None
        holds = step_held(BLOWER, action("idle"), holds, at(100))
        assert next_change(BLOWER, holds) == at(190)
        assert step_held(BLOWER, action("idle"), holds, at(189))["blower"].shown
        assert not step_held(BLOWER, action("idle"), holds, at(190))["blower"].shown

    def test_a_blip_restarts_the_wait(self) -> None:
        holds = step_held(BLOWER, action("idle"), {}, at(0))
        holds = step_held(BLOWER, action("heating"), holds, at(10))
        holds = step_held(BLOWER, action("idle"), holds, at(20))
        assert holds["blower"] == HoldState(False)
        holds = step_held(BLOWER, action("heating"), holds, at(30))
        assert next_change(BLOWER, holds) == at(75)

    def test_no_data_counts_as_not_holding(self) -> None:
        holds = step_held(BLOWER, action("heating"), {}, at(0))
        holds = step_held(BLOWER, {}, holds, at(10))
        assert holds["blower"] == HoldState(True, at(10))


DEFS = """\
conditions:
  heating:
    when: [{entity: climate.t, attribute: hvac_action, eq: heating}]
  blower:
    when: [heating]
    for: {on: 45s, off: 90s}
  fan_on:
    any: [blower, {entity: climate.t, attribute: hvac_action, eq: fan}]
  either:
    when: [{entity: climate.t, attribute: hvac_action, eq: heating}]
    for: 30s
"""

PAGE = """\
title: HVAC
elements:
  - {id: duct, type: line, from: [0, 0], to: [100, 0], flow: {when: [fan_on]}}
"""


def write(tmp_path: Path, defs: str = DEFS, page: str = PAGE) -> Path:
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "defs.yaml").write_text(defs)
    (tmp_path / "pages" / "hvac.yaml").write_text(page)
    (tmp_path / "displays.yaml").write_text(
        "displays: {tablet: {theme: lcd, size: [1000, 600], pages: [hvac]}}\n"
    )
    return tmp_path


class TestLoad:
    def test_for_holds_a_named_condition(self, tmp_path: Path) -> None:
        defs = load_config(write(tmp_path)).defs
        assert defs.held["blower"] == Held(
            defs.held["blower"].when, *(timedelta(seconds=s) for s in (45, 90))
        )
        assert defs.held["either"].on == defs.held["either"].off == timedelta(seconds=30)
        held = Condition(HeldRef("blower"), Op.EQ, "on")
        assert held in defs.conditions["fan_on"].terms[0].conditions
        assert (
            expression(defs.conditions["fan_on"]) == "blower (held) or climate.t[hvac_action] = fan"
        )

    def test_entities_inside_are_listed(self, tmp_path: Path) -> None:
        uses = entity_uses(load_config(write(tmp_path)))
        assert "defs:conditions.blower" in uses["climate.t"]
        assert not any(e.startswith("mfdhome.held") for e in uses)

    @pytest.mark.parametrize(
        ("defs", "page", "expected"),
        [
            (
                "conditions:\n  c: {when: [{channel: rate, gt: 0}], for: 30s}\n",
                PAGE.replace("fan_on", "c"),
                "conditions.c: a held condition is judged house-wide: use 'entity'",
            ),
            (
                "",
                PAGE
                + "defs:\n  conditions:\n    c: {when: [{entity: sensor.a, eq: on}], for: 30s}\n",
                "defs.conditions.c.for: a held condition is house-wide: define it in defs.yaml",
            ),
            (
                "conditions:\n  c: {when: [{entity: sensor.a, eq: on}], for: {on: 1s, of: 2s}}\n",
                PAGE.replace("fan_on", "c"),
                "unknown key 'of' (did you mean 'off'?)",
            ),
        ],
    )
    def test_errors(self, tmp_path: Path, defs: str, page: str, expected: str) -> None:
        with pytest.raises(ConfigError) as info:
            load_config(write(tmp_path, defs, page))
        messages = [f"{i.loc}: {i.message}" for i in info.value.issues]
        assert any(expected in m for m in messages), messages


class TestRuntime:
    def test_the_duct_flows_after_the_delay(self, tmp_path: Path) -> None:
        config = load_config(write(tmp_path))
        [duct] = config.pages["hvac"].elements
        assert isinstance(duct, LineElement)
        runtime = Runtime(config)
        runtime.update(action("idle"), at(0))
        assert runtime.state[held_key("blower")].state == "off"
        runtime.update(action("heating"), at(5))
        assert runtime.next_change() == at(35)  # 'either' (30s) is due before 'blower'
        runtime.update(action("heating"), at(35))
        assert runtime.next_change() == at(50)
        assert runtime.state[held_key("blower")].state == "off"
        flow = "#83a598"  # the LCD flow color: the duct's harpoon
        assert flow not in runtime.render("tablet")
        runtime.update(action("heating"), at(50))
        assert runtime.state[held_key("blower")].state == "on"
        assert runtime.next_change() is None
        assert flow in runtime.render("tablet")

    def test_reload_keeps_holds_still_defined(self, tmp_path: Path) -> None:
        runtime = Runtime(load_config(write(tmp_path)))
        runtime.update(action("idle"), at(0))
        runtime.update(action("heating"), at(5))
        runtime.reload(load_config(write(tmp_path, DEFS.replace("    for: 30s\n", ""))))
        assert set(runtime.holds) == {"blower"}
        assert runtime.next_change() == at(50)


def test_simulate_steps_to_each_held_change(tmp_path: Path) -> None:
    from mfdhome.simulate import play
    from mfdhome.sources.scenario import Scenario, Step

    config = load_config(write(tmp_path))
    heating = action("heating")["climate.t"]
    scenario = Scenario(action("idle"), (Step(timedelta(seconds=5), {"climate.t": heating}),))
    moments = [(m.at, r.state[held_key("blower")].state) for m, r in play(config, scenario, T0)]
    assert (timedelta(seconds=50), "on") in moments
    assert (timedelta(seconds=35), "off") in moments  # 'either' changed at 35 s
