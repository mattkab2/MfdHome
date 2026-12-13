"""The alert catalogue (``mfdhome alerts``) and conditions as text."""

import textwrap
from datetime import timedelta
from pathlib import Path

from mfdhome.conditions.describe import condition, duration, expression
from mfdhome.conditions.model import AllOf, AnyOf, ChannelRef, Condition, Op, RefOperand
from mfdhome.config.catalogue import catalogue
from mfdhome.config.load import load_alerts
from mfdhome.model.binding import EntityRef, Statistic


def test_duration() -> None:
    assert [duration(timedelta(seconds=s)) for s in (0, 90, 300, 7200, 86400, 5400)] == [
        "0s",
        "90s",
        "5m",
        "2h",
        "1d",
        "90m",
    ]


def test_conditions() -> None:
    soc = EntityRef("sensor.soc")
    temp = EntityRef("climate.x", "current_temperature")
    assert condition(Condition(soc, Op.LE, 25.0)) == "sensor.soc ≤ 25"
    assert condition(Condition(soc, Op.IN, ("a", "b"))) == "sensor.soc in (a, b)"
    assert condition(Condition(soc, Op.NOT_IN, ("a",))) == "sensor.soc not in (a)"
    assert condition(Condition(soc, Op.BETWEEN, (1.0, 2.5))) == "sensor.soc between 1 and 2.5"
    assert condition(Condition(soc, Op.UNAVAILABLE, True)) == "sensor.soc unavailable"
    assert condition(Condition(soc, Op.UNAVAILABLE, False)) == "sensor.soc available"
    seen = Condition(soc, Op.OLDER_THAN, timedelta(hours=25))
    assert condition(seen) == "sensor.soc older than 25h"
    setpoint = RefOperand(EntityRef("climate.x", "temperature"), offset=-3.0)
    assert condition(Condition(temp, Op.LT, setpoint)) == (
        "climate.x[current_temperature] < climate.x[temperature] - 3"
    )
    link = RefOperand(EntityRef("sensor.speed"), scale=0.8)
    assert (
        condition(Condition(EntityRef("sensor.rx"), Op.GT, link))
        == "sensor.rx > sensor.speed * 0.8"
    )
    gas = EntityRef("sensor.gas", stat=Statistic("change", "today"), scale=1000)
    assert condition(Condition(gas, Op.GT, 5.0)) == "sensor.gas (change/today) * 1000 > 5"
    assert condition(Condition(ChannelRef("value"), Op.EQ, "on")) == "value = on"
    assert condition(Condition(soc, Op.EQ, 1.0), {"sensor.soc": "{entity}"}) == "{entity} = 1"


def test_expressions_factor_what_every_term_shares() -> None:
    armed, a, b = (Condition(EntityRef(f"s.{n}"), Op.EQ, "on") for n in ("armed", "a", "b"))
    assert expression(AnyOf((AllOf((armed, a)), AllOf((armed, b))))) == (
        "s.armed = on and (s.a = on or s.b = on)"
    )
    assert (
        expression(AnyOf((AllOf((a,)), AllOf((armed, b)))))
        == "s.a = on or (s.armed = on and s.b = on)"
    )
    assert expression(AnyOf()) == "never"
    assert expression(AnyOf((AllOf(),))) == "always"


def test_catalogue(tmp_path: Path) -> None:
    path = tmp_path / "alerts.yaml"
    path.write_text(
        textwrap.dedent(
            """\
            systems: {B: {label: B}, A: {label: A}}
            links: {hub: {when: [{entity: sensor.hub, eq: ready}]}}
            alerts:
              - {id: smoke, severity: warning, system: A, message: SMOKE, life_safety: true,
                 when: [{entity: binary_sensor.smoke, eq: on}]}
              - id: door
                severity: advisory
                system: B
                message: DOOR OPEN
                short: OPEN
                escalate: 55m
                for: 5m
                requires: [hub]
                each:
                  - {entity: binary_sensor.front, short: FRNT}
                  - {entity: binary_sensor.back, short: BACK, for: 1h}
                when: [{eq: on}]
              - id: down
                severity: caution
                system: B
                message: DOWN
                each:
                  - {short: GW, when: [{entity: sensor.gw, eq: off}]}
                  - {short: SW, when: [{entity: sensor.sw, eq: off}, {entity: sensor.gw, eq: on}]}
              - id: batt
                system: B
                message: BATTERY
                short: BATT LO
                levels:
                  - {severity: caution, when: [{entity: sensor.soc, le: 25}]}
                  - {severity: warning, short: BAT CRIT, when: [{entity: sensor.soc, le: 10}]}
                clear: [{entity: sensor.soc, ge: 30}]
            """
        )
    )
    assert catalogue(load_alerts(path)).splitlines()[2:] == [
        "| B | `door.*` (FRNT, BACK) | A, C after 55m | OPEN | FRNT: 5m; BACK: 1h"
        " | {entity} = on; requires hub |",
        "| B | `down.*` (GW, SW) | C | DOWN |  | GW: sensor.gw = off;"
        " SW: sensor.sw = off and sensor.gw = on |",
        "| B | `batt` | C/W | BATT LO, BAT CRIT |  | C: sensor.soc ≤ 25; W: sensor.soc ≤ 10;"
        " clears when sensor.soc ≥ 30 |",
        "| A | `smoke` | W, life safety | SMOKE |  | binary_sensor.smoke = on |",
    ]
