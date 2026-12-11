"""0.12 house data: fractions of another value, age conditions, zero bridging,
statistics values and offline render at the dump's time."""

import asyncio
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiohttp
import pytest

from mfdhome.cli import render_time
from mfdhome.conditions import Condition, EvalContext, Op, RefOperand, check
from mfdhome.conditions.values import read
from mfdhome.config import ConfigError, load_alerts, load_config
from mfdhome.config.inventory import entity_uses, statistics
from mfdhome.mfd import evaluate_alerts
from mfdhome.model import EntityRef, snapshot_from_ha_states
from mfdhome.model.binding import Statistic
from mfdhome.model.state import EntityState
from mfdhome.server.runtime import Runtime
from mfdhome.sources.bridging import bridge_zeros
from mfdhome.sources.ha import HomeAssistant, statistic_request, statistic_state
from tests.fake_ha import TOKEN, FakeHA
from tests.support import T0, ha_state
from tests.test_ha_client import Recorder, ServerFactory

SYSTEMS = "systems: {NET: {label: NET}}\n"


def alerts_from(tmp_path: Path, body: str):  # type: ignore[no-untyped-def]
    path = tmp_path / "alerts.yaml"
    path.write_text(SYSTEMS + textwrap.dedent(body))
    return load_alerts(path).alerts


def errors(tmp_path: Path, body: str) -> str:
    with pytest.raises(ConfigError) as info:
        alerts_from(tmp_path, body)
    return str(info.value)


def snap(**states: str):  # type: ignore[no-untyped-def]
    return snapshot_from_ha_states([ha_state(e.replace("__", "."), s) for e, s in states.items()])


# --- thresholds as a fraction of another value ---------------------------------------


SATURATED = """\
alerts:
  - id: sat
    severity: advisory
    system: NET
    message: LINK SATURATED
    short: SAT
    when: [{entity: sensor.port_rx, gt: {entity: sensor.port_speed, scale: 0.8}}]
"""


@pytest.mark.parametrize(
    ("rx", "speed", "raised"),
    [("801", "1000", True), ("799", "1000", False), ("90", "100", True), ("90", "x", False)],
)
def test_scale_multiplies_the_compared_value(
    tmp_path: Path, rx: str, speed: str, raised: bool
) -> None:
    alerts = alerts_from(tmp_path, SATURATED)
    state = snap(sensor__port_rx=rx, sensor__port_speed=speed)
    assert bool(evaluate_alerts(alerts, state)) is raised


def test_scale_then_offset() -> None:
    cond = Condition(EntityRef("sensor.a"), Op.GT, RefOperand(EntityRef("sensor.b"), 5, 0.5))
    assert check(cond, EvalContext(snap(sensor__a="56", sensor__b="100")))  # > 0.5*100 + 5
    assert not check(cond, EvalContext(snap(sensor__a="55", sensor__b="100")))


def test_scale_zero_is_an_error(tmp_path: Path) -> None:
    assert "'scale' must not be 0" in errors(tmp_path, SATURATED.replace("0.8", "0"))


# --- age condition -------------------------------------------------------------------

SEEN = EntityRef("sensor.door_last_seen")
QUIET = Condition(SEEN, Op.OLDER_THAN, timedelta(hours=25))


@pytest.mark.parametrize(
    ("seen", "now", "expected"),
    [
        ("2025-12-30T00:00:00+00:00", T0, True),
        (T0.isoformat(), T0, False),
        ("2025-12-30T00:00:00+00:00", None, False),  # no evaluation time
        ("not a time", T0, False),
        ("2025-12-30T00:00:00", T0, False),  # no zone: can't be compared
        ("unavailable", T0, False),
    ],
)
def test_older_than(seen: str, now: datetime | None, expected: bool) -> None:
    state = snapshot_from_ha_states([ha_state("sensor.door_last_seen", seen)])
    assert check(QUIET, EvalContext(state, now=now)) is expected


def test_older_than_in_an_alert_takes_days(tmp_path: Path) -> None:
    alerts = alerts_from(
        tmp_path,
        """\
        alerts:
          - id: backup_old
            severity: advisory
            system: NET
            message: NO RECENT BACKUP
            short: BACKUP
            when: [{entity: sensor.last_backup, older_than: 7d}]
        """,
    )
    week_ago = (T0 - timedelta(days=8)).isoformat()
    state = snapshot_from_ha_states([ha_state("sensor.last_backup", week_ago)])
    assert evaluate_alerts(alerts, state, now=T0) == {"backup_old": alerts[0].severity}
    assert evaluate_alerts(alerts, state) == {}  # no clock, no age


# --- zero bridging -------------------------------------------------------------------

RX = "sensor.port_rx"
LIMITS = {RX: timedelta(seconds=60)}


def reading(value: str, at: datetime) -> dict[str, EntityState]:
    return {RX: EntityState(value, {}, at)}


def test_a_zero_soon_after_a_reading_counts_as_that_reading() -> None:
    _, memory = bridge_zeros(reading("42.5", T0), LIMITS, {}, T0)
    later = T0 + timedelta(seconds=27)
    bridged, memory = bridge_zeros(reading("0.0", later), LIMITS, memory, later)
    assert bridged[RX].state == "42.5"
    much_later = T0 + timedelta(seconds=61)
    real_zero, _ = bridge_zeros(reading("0.0", much_later), LIMITS, memory, much_later)
    assert real_zero[RX].state == "0.0"  # a real drop shows once the limit passes


def test_bridging_leaves_other_entities_and_missing_data_alone() -> None:
    state = {**reading("unavailable", T0), "sensor.other": EntityState("0", {}, T0)}
    out, memory = bridge_zeros(state, LIMITS, {RX: ("5", T0)}, T0)
    assert out[RX].state == "unavailable" and out["sensor.other"].state == "0"
    assert memory == {RX: ("5", T0)}


def test_runtime_bridges_before_alerts_see_it(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    (config_dir / "pages").mkdir(parents=True)
    (config_dir / "defs.yaml").write_text(f"bridge_zero:\n  {RX}: 60s\n")
    runtime = Runtime(load_config(config_dir))
    runtime.update(reading("42.5", T0), T0)
    runtime.update(reading("0", T0 + timedelta(seconds=27)), T0 + timedelta(seconds=27))
    assert runtime.state[RX].state == "42.5"
    assert entity_uses(runtime.config)[RX] == ["defs:bridge_zero"]


def test_bridge_zero_is_house_wide(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    (config_dir / "pages").mkdir(parents=True)
    (config_dir / "pages" / "p.yaml").write_text(
        f"page: p\ntitle: P\ncanvas: {{width: 100, height: 100}}\n"
        f"defs: {{bridge_zero: {{{RX}: 60s}}}}\nelements: []\n"
    )
    with pytest.raises(ConfigError, match="bridge_zero is house-wide"):
        load_config(config_dir)


# --- statistics values -----------------------------------------------------------------

GAS_TODAY = """\
alerts:
  - id: dry
    severity: advisory
    system: NET
    message: DRY
    short: DRY
    when: [{entity: sensor.humidity, stat: mean, window: 24h, lt: 25}]
"""


def test_a_statistic_is_read_from_its_own_snapshot_entry(tmp_path: Path) -> None:
    [alert] = alerts_from(tmp_path, GAS_TODAY)
    stat = Statistic("mean", "86400s")
    state = {stat.key("sensor.humidity"): EntityState("22.0"), "sensor.humidity": EntityState("40")}
    assert evaluate_alerts([alert], state) == {"dry": alert.severity}
    ref = EntityRef("sensor.humidity", stat=stat)
    assert ref.key == "sensor.humidity#mean/86400s" and read(ref, state).number == 22.0
    assert evaluate_alerts([alert], {"sensor.humidity": EntityState("10")}) == {}  # not fetched


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("stat: mean", "'stat' and 'window' go together"),
        ("stat: mean, window: fortnight", "expected one of today, week, month"),
        ("stat: mean, window: 24h, attribute: x", "no 'attribute'"),
        ("stat: median, window: 24h", "stat"),
    ],
)
def test_statistic_errors(tmp_path: Path, change: str, message: str) -> None:
    body = GAS_TODAY.replace("stat: mean, window: 24h", change)
    assert message in errors(tmp_path, body)


def test_the_config_lists_its_statistics(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    (config_dir / "pages").mkdir(parents=True)
    (config_dir / "alerts.yaml").write_text(SYSTEMS + GAS_TODAY)
    (config_dir / "pages" / "p.yaml").write_text(
        textwrap.dedent("""\
        page: p
        title: P
        canvas: {width: 200, height: 200}
        elements:
          - id: gas
            type: sensor
            at: [50, 50]
            bind: {state: {entity: sensor.gas, stat: change, window: today}}
        """)
    )
    config = load_config(config_dir)
    assert statistics(config) == {
        ("sensor.humidity", Statistic("mean", "86400s")),
        ("sensor.gas", Statistic("change", "today")),
    }
    assert "sensor.gas" in entity_uses(config)


def test_statistic_requests_and_results() -> None:
    today = statistic_request(7, "sensor.gas", Statistic("change", "today"))
    assert today == {
        "id": 7,
        "type": "recorder/statistic_during_period",
        "statistic_id": "sensor.gas",
        "types": ["change"],
        "calendar": {"period": "day"},
    }
    rolling = statistic_request(8, "sensor.h", Statistic("mean", "86400s"))
    assert rolling["rolling_window"] == {"duration": {"seconds": 86400}}
    source = {"sensor.gas": EntityState("10", {"unit_of_measurement": "ft³"})}
    value = statistic_state("sensor.gas", Statistic("change", "today"), {"change": 31.0}, source)
    assert value == EntityState("31.0", {"unit_of_measurement": "ft³"})
    gap = statistic_state("sensor.gas", Statistic("change", "today"), {}, source)
    assert not gap.available


async def test_client_fetches_wanted_statistics(aiohttp_server: ServerFactory) -> None:
    states = [
        {"entity_id": "sensor.gas", "state": "100", "attributes": {"unit_of_measurement": "ft³"}}
    ]
    fake = FakeHA(states, {"sensor.gas": {"change": 31.0}})
    server = await aiohttp_server(fake.app())
    stat = Statistic("change", "today")
    async with aiohttp.ClientSession() as session:
        client = HomeAssistant(
            str(server.make_url("")), TOKEN, session, statistics=lambda: {("sensor.gas", stat)}
        )
        once = await client.states_once({("sensor.gas", stat)})
        assert once[stat.key("sensor.gas")].state == "31.0"
        recorder = Recorder()
        task = asyncio.create_task(client.run(recorder))
        try:
            for _ in range(20):
                if stat.key("sensor.gas") in client.snapshot and "sensor.gas" in client.snapshot:
                    break
                await recorder.wait()
            assert (
                client.snapshot[stat.key("sensor.gas")].attributes["unit_of_measurement"] == "ft³"
            )
        finally:
            task.cancel()


# --- offline render at the dump's time --------------------------------------------------


def test_render_time() -> None:
    state = {
        "a": EntityState("1", {}, T0),
        "b": EntityState("2", {}, T0 - timedelta(hours=1)),
        "c": EntityState("3"),
    }
    assert render_time(state, None) == T0
    assert render_time(state, "2026-01-02T03:04:05") == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert render_time({}, None).tzinfo is not None  # no report times: the wall clock
    with pytest.raises(ValueError, match="--now"):
        render_time(state, "yesterday")
