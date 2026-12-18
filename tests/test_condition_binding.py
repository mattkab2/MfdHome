"""Bindings from a condition (``{when: [...]}``): a channel reads ``on``/``off``."""

from pathlib import Path

import pytest

from mfdhome.conditions.evaluate import OFF, ON, EvalContext
from mfdhome.conditions.hold import HoldState, held_states
from mfdhome.conditions.model import AnyOf, ChannelRef, Condition, HeldRef, Op
from mfdhome.conditions.values import MISSING
from mfdhome.config import ConfigError, load_config
from mfdhome.config.inventory import entity_uses
from mfdhome.model import ConditionBinding, EntityRef, SymbolElement, snapshot_from_ha_states
from mfdhome.model.page import Page
from mfdhome.render import render_element
from mfdhome.symbols import get_symbol
from mfdhome.themes import LCD
from tests.support import ha_state
from tests.test_hvac import filled

HEATING = AnyOf.single(Condition(EntityRef("climate.t", "hvac_action"), Op.EQ, "heating"))


def ctx(*states: dict[str, object]) -> EvalContext:
    return EvalContext(snapshot_from_ha_states(list(states)), {"x": ConditionBinding(HEATING)})


class TestValue:
    def test_on_while_it_holds_off_otherwise(self) -> None:
        on = ctx(ha_state("climate.t", "heat", hvac_action="heating"))
        off = ctx(ha_state("climate.t", "heat", hvac_action="idle"))
        assert on.value(ChannelRef("x")) == ON
        assert off.value(ChannelRef("x")) == OFF

    def test_no_data_when_everything_it_reads_is_missing(self) -> None:
        assert ctx().value(ChannelRef("x")) == MISSING
        assert ctx(ha_state("climate.t", "unavailable")).value(ChannelRef("x")) == MISSING


DEFS = """\
conditions:
  heating:
    when: [{entity: climate.t, attribute: hvac_action, eq: heating}]
  blower:
    when: [heating]
    for: {on: 30s, off: 120s}
"""

PAGE = """\
title: HVAC
elements:
  - id: furnace
    type: furnace
    at: [100, 100]
    bind:
      action: {entity: climate.t, attribute: hvac_action}
      blower: {when: [blower]}
  - id: fan
    type: gauge
    at: [300, 100]
    bind: {value: {any: [{entity: fan.f, eq: on}, {entity: sensor.s, gt: 3}]}}
"""


def write(tmp_path: Path, defs: str = DEFS, page: str = PAGE) -> Path:
    (tmp_path / "pages").mkdir(exist_ok=True)
    (tmp_path / "defs.yaml").write_text(defs)
    (tmp_path / "pages" / "hvac.yaml").write_text(page)
    (tmp_path / "displays.yaml").write_text(
        "displays: {tablet: {theme: lcd, size: [1000, 600], pages: [hvac]}}\n"
    )
    return tmp_path


def element(page: Page, element_id: str) -> SymbolElement:
    found = next(e for e in page.elements if e.id == element_id)
    assert isinstance(found, SymbolElement)
    return found


class TestLoad:
    def test_when_and_any(self, tmp_path: Path) -> None:
        config = load_config(write(tmp_path))
        furnace, fan = (element(config.pages["hvac"], i) for i in ("furnace", "fan"))
        assert furnace.bind["blower"] == ConditionBinding(
            AnyOf.single(Condition(HeldRef("blower"), Op.EQ, "on"))
        )
        assert isinstance(furnace.bind["action"], EntityRef)
        assert isinstance(fan.bind["value"], ConditionBinding)
        assert len(fan.bind["value"].expr.terms) == 2

    def test_entities_inside_are_listed(self, tmp_path: Path) -> None:
        uses = entity_uses(load_config(write(tmp_path)))
        assert uses["fan.f"] == uses["sensor.s"] == ["hvac:fan"]

    @pytest.mark.parametrize(
        ("binding", "expected"),
        [
            (
                "{when: [{channel: action, eq: heating}]}",
                "bind.blower.when[0].channel: a binding's condition has no channels; use 'entity'",
            ),
            (
                "{when: [uses_channel]}",
                "condition 'uses_channel' uses channel 'action'; "
                "a binding's condition can only use 'entity'",
            ),
            ("{when: [], any: []}", "give exactly one of 'any' or 'when'"),
            ("{when: [nope]}", "unknown condition 'nope'"),
            ("{entitty: fan.f}", "unknown key 'entitty'"),
        ],
    )
    def test_errors(self, tmp_path: Path, binding: str, expected: str) -> None:
        defs = DEFS + "  uses_channel:\n    when: [{channel: action, eq: heating}]\n"
        page = PAGE.replace("{when: [blower]}", binding)
        with pytest.raises(ConfigError) as info:
            load_config(write(tmp_path, defs, page))
        messages = [f"{i.loc}: {i.message}" for i in info.value.issues]
        assert any(expected in m for m in messages), messages


class TestFurnaceBlower:
    """The fan follows the held blower condition, not the burner."""

    def render(self, tmp_path: Path, action: str, blower_shown: bool) -> str:
        furnace = element(load_config(write(tmp_path)).pages["hvac"], "furnace")
        state = snapshot_from_ha_states([ha_state("climate.t", "heat", hvac_action=action)])
        state = {**state, **held_states({"blower": HoldState(blower_shown)})}
        return render_element(furnace, state, LCD)

    def test_fan_waits_for_the_blower(self, tmp_path: Path) -> None:
        starting = self.render(tmp_path, "heating", blower_shown=False)
        assert filled(starting, "path") and not filled(starting, "circle")

    def test_fan_runs_on_after_the_call(self, tmp_path: Path) -> None:
        running_on = self.render(tmp_path, "idle", blower_shown=True)
        assert not filled(running_on, "path") and filled(running_on, "circle")

    def test_params_unchanged_without_a_blower(self) -> None:
        assert get_symbol("furnace").params({})["blower_on"] == {"on", "true", "running"}
