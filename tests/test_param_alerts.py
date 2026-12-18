"""Parameterized alerts: one alert per instance (its own latch, acknowledgement and
log rows), all lighting one shared tile that expands into a tile per lit instance."""

import textwrap
from pathlib import Path

import pytest

from mfdhome.config import ConfigError
from mfdhome.config.load import load_alerts, load_page
from mfdhome.mfd import EMPTY_BOARD, acknowledge, evaluate_alerts, step
from mfdhome.mfd.alerts import Phase
from mfdhome.model import AlertTile, Status, snapshot_from_ha_states
from mfdhome.model.alert import Severity
from mfdhome.render.alerts import AlertView
from mfdhome.symbols.tile import TileLook
from tests.support import T0, ha_state

ALERTS = """\
systems: {WATER: {label: WATER}}
alerts:
  - id: leak
    severity: warning
    system: WATER
    message: LEAK DETECTED
    short: LEAK
    each:
      - {entity: binary_sensor.leak_basement, short: BSM, name: BASEMENT}
      - {entity: binary_sensor.leak_kitchen, short: KTCH, name: KITCHEN}
    any:
      - {eq: on}
      - all: [{unavailable: true}, {entity: valve.main_water, eq: open}]
  - id: pressure
    severity: caution
    system: WATER
    message: WATER PRESSURE
    short: PRESS
    for: 2m
    each:
      - {short: LO, name: LOW, when: [{entity: sensor.water_pressure, lt: 30}]}
      - {short: HI, name: HIGH, when: [{entity: sensor.water_pressure, gt: 80}]}
"""


def load(tmp_path: Path, body: str = ALERTS) -> AlertView:
    path = tmp_path / "alerts.yaml"
    path.write_text(textwrap.dedent(body))
    alerts = load_alerts(path)
    return AlertView(alerts.alerts, alerts.systems)


def errors(tmp_path: Path, body: str) -> list[str]:
    with pytest.raises(ConfigError) as info:
        load(tmp_path, body)
    return [f"{i.loc}: {i.message}" for i in info.value.issues]


def state(**states: str) -> dict:
    return snapshot_from_ha_states([ha_state(e.replace("__", "."), s) for e, s in states.items()])


def test_each_instance_is_an_alert(tmp_path: Path) -> None:
    view = load(tmp_path)
    leak = AlertTile("leak", "LEAK")
    assert [(a.id, a.message, a.label, a.tile) for a in view.alerts] == [
        ("leak.bsm", "LEAK DETECTED: BASEMENT", "LEAK\nBSM", leak),  # LEAK BSM: over 7
        ("leak.ktch", "LEAK DETECTED: KITCHEN", "LEAK\nKTCH", leak),
        ("pressure.lo", "WATER PRESSURE: LOW", "PRESS\nLO", AlertTile("pressure", "PRESS")),
        ("pressure.hi", "WATER PRESSURE: HIGH", "PRESS\nHI", AlertTile("pressure", "PRESS")),
    ]
    assert {a.severity for a in view.alerts[:2]} == {Severity.WARNING}
    assert view.alerts[2].hold.total_seconds() == 120  # the alert's settings, per instance


def test_the_instance_entity_fills_items_without_one(tmp_path: Path) -> None:
    alerts = load(tmp_path).alerts
    wet = state(binary_sensor__leak_basement="on", binary_sensor__leak_kitchen="off")
    assert set(evaluate_alerts(alerts, wet)) == {"leak.bsm"}
    gone = state(
        binary_sensor__leak_basement="off",
        binary_sensor__leak_kitchen="unavailable",
        valve__main_water="open",
    )
    assert set(evaluate_alerts(alerts, gone)) == {"leak.ktch"}  # inside 'all' too
    assert set(evaluate_alerts(alerts, state(sensor__water_pressure="90"))) == {"pressure.hi"}


def test_one_tile_dark_a_tile_per_lit_instance(tmp_path: Path) -> None:
    view = load(tmp_path)
    live = state(binary_sensor__leak_basement="off", binary_sensor__leak_kitchen="off")
    dark = view.tiles("WATER", live)
    assert [(t.label, t.look, t.alerts) for t in dark] == [
        ("LEAK", TileLook(None, dots=frozenset({2})), ("leak.bsm", "leak.ktch")),
        (
            "PRESS",
            TileLook(None, unavailable=True, dots=frozenset({1})),
            ("pressure.lo", "pressure.hi"),
        ),
    ]
    board = step(EMPTY_BOARD, view.alerts, {"leak.bsm", "leak.ktch"}, T0)
    board = acknowledge(board, "workshop", T0, ["leak.bsm"])  # one instance at a time
    lit = AlertView(view.alerts, view.systems, board).tiles("WATER", live)
    assert [(t.label, t.look, t.alerts) for t in lit[:2]] == [
        ("LEAK\nBSM", TileLook(Status.WARNING, dots=frozenset({2}), filled=3), ("leak.bsm",)),
        (
            "LEAK\nKTCH",
            TileLook(Status.WARNING, attention=True, dots=frozenset({2}), filled=3),
            ("leak.ktch",),
        ),
    ]
    assert board["leak.ktch"].phase is Phase.ACTIVE_UNACKED


def test_status_may_name_the_alert_or_an_instance(tmp_path: Path) -> None:
    view = load(tmp_path)
    board = step(EMPTY_BOARD, view.alerts, {"leak.ktch"}, T0)
    lit = AlertView(view.alerts, view.systems, board)
    assert lit.active_status((), ("leak",)) is Status.WARNING
    assert lit.active_status((), ("leak.ktch",)) is Status.WARNING
    assert lit.active_status((), ("leak.bsm",)) is None
    (tmp_path / "pages").mkdir()
    page = tmp_path / "pages" / "p.yaml"
    page.write_text(
        "page: p\ntitle: P\ncanvas: {width: 100, height: 100}\nelements:\n"
        "  - {id: s, type: sensor, at: [50, 50], bind: {state: binary_sensor.x},\n"
        "     status: {alerts: [leak, leak.bsm]}}\n"
    )
    load_page(page, alerts=load_alerts(tmp_path / "alerts.yaml"))  # both names are known


def test_errors(tmp_path: Path) -> None:
    msgs = errors(
        tmp_path,
        """\
        systems: {W: {label: W}}
        alerts:
          - {id: a, severity: caution, system: W, message: A, each: []}
          - id: b
            severity: caution
            system: W
            message: B
            when: [{eq: on}]
            each:
              - {short: X, entity: sensor.x, when: [{entity: sensor.y, eq: 1}]}
              - {short: LONGER, entity: sensor.y, extra: 1}
              - {short: LONGER NAME, entity: sensor.z}
              - {short: x, entity: sensor.w}
              - {short: X, entity: sensor.v}
          - {id: c, severity: caution, system: W, each: [{short: X, entity: sensor.x}]}
        """,
    )
    assert "alerts[0].each: 'each' lists the alert's instances" in msgs
    assert (
        "alerts[1].each[0]: give the condition on the alert or on each instance, not both" in msgs
    )
    assert any(m.startswith("alerts[1].each[1].extra: unknown key 'extra'") for m in msgs)
    assert any(m.startswith("alerts[1].each[2].short: tile label 'B / LONGER NAME'") for m in msgs)
    assert "alerts[1].each[4].id: duplicate alert id 'b.x'" in msgs  # 'x' and 'X' collide
    assert any(m == "alerts[2].message: required, but missing" for m in msgs)


def test_two_lines_for_every_instance_once_one_needs_them(tmp_path: Path) -> None:
    body = """\
    systems: {W: {label: W}}
    alerts:
      - id: tank
        system: W
        message: TANK LOW
        short: TANK
        each:
          - {entity: sensor.a, short: A}
          - {entity: sensor.b, short: B}
        levels:
          - {severity: caution, when: [{lt: 30}]}
          - {severity: warning, short: TANKDRY, message: TANK DRY, when: [{lt: 5}]}
    """
    tank = {a.id: a for a in load(tmp_path, body).alerts}
    assert tank["tank.a"].label == "TANK\nA"  # 'TANKDRY B' wouldn't fit on one line
    assert tank["tank.b"].label_at(Severity.WARNING) == "TANKDRY\nB"
    one_line = body.replace("short: TANKDRY", "short: DRY")
    assert load(tmp_path, one_line).alerts[0].label_at(Severity.WARNING) == "DRY A"


def test_an_instance_may_set_its_own_severity_and_hold(tmp_path: Path) -> None:
    body = """\
    systems: {W: {label: W}}
    alerts:
      - id: offline
        severity: caution
        system: W
        message: OFFLINE
        for: 10m
        each:
          - {entity: sensor.a, short: A}
          - {entity: sensor.b, short: B, severity: advisory, for: 1h}
        when: [{unavailable: true}]
    """
    a, b = load(tmp_path, body).alerts
    assert (a.severity, a.hold.total_seconds()) == (Severity.CAUTION, 600)
    assert (b.severity, b.hold.total_seconds()) == (Severity.ADVISORY, 3600)
    assert a.tile == b.tile  # still one shared tile


def test_an_instance_of_an_alert_with_levels_has_no_severity(tmp_path: Path) -> None:
    msgs = errors(
        tmp_path,
        """\
        systems: {W: {label: W}}
        alerts:
          - id: tank
            system: W
            message: TANK
            each: [{entity: sensor.a, short: A, severity: warning}]
            levels: [{severity: caution, when: [{lt: 30}]}]
        """,
    )
    assert msgs == ["alerts[0].each[0].severity: an alert with 'levels' has no 'severity'"]
