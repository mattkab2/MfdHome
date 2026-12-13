"""``mfdhome simulate``: scenarios through the runtime on a simulated clock."""

import json
import textwrap
from datetime import timedelta
from pathlib import Path

import pytest

from mfdhome.cli import main
from mfdhome.config import ConfigError, load_config
from mfdhome.config.load import load_scenario
from mfdhome.simulate import elapsed, simulate, unknown_ids
from tests.support import T0

EXAMPLES = Path(__file__).parent.parent / "examples"
CONFIG = load_config(EXAMPLES / "config")
HOUSE = EXAMPLES / "scenarios" / "house_normal.json"


def scenario(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "scenario.yaml"
    path.write_text(f"states: {HOUSE}\n" + textwrap.dedent(body))
    return path


def timeline(tmp_path: Path, body: str, until: timedelta | None = None) -> list[str]:
    result = simulate(CONFIG, load_scenario(scenario(tmp_path, body)), T0, until)
    return [f"{elapsed(line.at)} {line.text}" for line in result.lines]


@pytest.mark.parametrize("path", sorted((EXAMPLES / "scenarios").glob("*.yaml")), ids=str)
def test_example_scenarios_meet_their_expectations(path: Path) -> None:
    loaded = load_scenario(path)
    assert loaded.expect and not unknown_ids(CONFIG, loaded)
    assert simulate(CONFIG, loaded, T0).failures == 0


def test_holds_and_escalation_play_out_after_the_last_step(tmp_path: Path) -> None:
    # continuous_flow: caution after 30m of flow, a warning 2h later (after another hold)
    lines = timeline(tmp_path, "steps: [{at: 0s, set: {sensor.water_flow: '2'}}]\n")
    assert lines == [
        "0:30:00 RAISED    CAUTION  continuous_flow: CONTINUOUS WATER FLOW",
        "0:30:00 BANNER    continuous_flow",
        "3:00:00 ESCALATED WARNING  continuous_flow: CONTINUOUS WATER FLOW",
    ]


def test_until_stops_early(tmp_path: Path) -> None:
    body = "steps: [{at: 0s, set: {sensor.water_flow: '2'}}]\n"
    assert timeline(tmp_path, body, until=timedelta(hours=1))[-1].startswith("0:30:00")


def test_acknowledgements_and_captions(tmp_path: Path) -> None:
    body = """\
    steps:
      - {at: 10s, set: {binary_sensor.grid_connected: "off"}, caption: Grid lost}
      - {at: 20s, set: {sensor.battery_soc: "8"}}
      - {at: 30s, ack: banner, by: tablet}
      - {at: 40s, set: {binary_sensor.grid_connected: "on"}}
      - {at: 50s, ack: [grid_lost]}
      - {at: 60s, set: {binary_sensor.grid_connected: "off"}}
      - {at: 70s, ack: all}
    """
    assert timeline(tmp_path, body) == [
        '0:00:10 "Grid lost"',
        "0:00:10 RAISED    WARNING  grid_lost: GRID POWER LOST",
        "0:00:10 BANNER    grid_lost",
        "0:00:20 RAISED    WARNING  battery: BATTERY CRITICAL",
        "0:00:20 BANNER    battery",  # most recent first within a severity
        "0:00:30 ACKED     WARNING  battery by tablet",
        "0:00:30 BANNER    grid_lost",
        "0:00:40 CLEARED   WARNING  grid_lost: GRID POWER LOST",  # latched
        "0:00:50 ACKED     WARNING  grid_lost by scenario",  # dismissed
        "0:00:50 BANNER    none",
        "0:01:00 RAISED    WARNING  grid_lost: GRID POWER LOST",
        "0:01:00 BANNER    grid_lost",
        "0:01:10 ACKED     WARNING  grid_lost by scenario",
        "0:01:10 BANNER    none",
    ]


def test_expectations(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    body = """\
    steps: [{at: 10s, set: {binary_sensor.grid_connected: "off"}}]
    expect:
      - {at: 20s, lit: [grid_lost], banner: grid_lost}
      - {at: 20s, lit: [battery], includes: [battery], banner: null}
    """
    path = scenario(tmp_path, body)
    result = simulate(CONFIG, load_scenario(path), T0)
    assert result.failures == 1
    assert [line.text for line in result.lines if line.failed] == [
        "EXPECT    lit: also grid_lost; missing battery; includes: missing battery;"
        " banner: expected none, got grid_lost"
    ]
    assert main(["simulate", str(EXAMPLES / "config"), str(path)]) == 1
    assert "1 expectations failed" in capsys.readouterr().err


def test_unknown_alert_ids(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    body = "steps: [{at: 0s, ack: [nope]}]\nexpect: [{at: 1s, includes: [nada], banner: zip}]\n"
    path = scenario(tmp_path, body)
    assert unknown_ids(CONFIG, load_scenario(path)) == ["nada", "nope", "zip"]
    with pytest.raises(SystemExit, match="unknown alerts nada, nope, zip"):
        main(["simulate", str(EXAMPLES / "config"), str(path)])


def test_an_expectation_checks_something(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="give 'lit', 'includes' or 'banner'"):
        load_scenario(scenario(tmp_path, "expect: [{at: 1s}]\n"))


def test_cli_prints_the_timeline(capsys: pytest.CaptureFixture[str]) -> None:
    grid = EXAMPLES / "scenarios" / "grid_outage.yaml"
    assert main(["simulate", str(EXAMPLES / "config"), str(grid), "--until", "1m"]) == 0
    out = capsys.readouterr().out
    assert "   0:00:20  RAISED    WARNING  grid_lost: GRID POWER LOST\n" in out
    assert "CONNECTION" not in out  # after --until
    with pytest.raises(SystemExit, match="not a duration: 'soon'"):
        main(["simulate", str(EXAMPLES / "config"), str(grid), "--until", "soon"])


def test_elapsed() -> None:
    assert elapsed(timedelta(seconds=3723)) == "1:02:03"
    assert elapsed(timedelta(days=2, seconds=30)) == "2d 0:00:30"


def test_holds_running_in_the_starting_states_dont_keep_it_going(tmp_path: Path) -> None:
    states = json.loads(HOUSE.read_text())
    for item in states:
        if item["entity_id"] == "sensor.water_flow":
            item["state"] = "2"  # continuous_flow is already holding (30m)
    (tmp_path / "flowing.json").write_text(json.dumps(states))
    path = tmp_path / "scenario.yaml"
    path.write_text(
        "states: flowing.json\nsteps: [{at: 1m, set: {binary_sensor.grid_connected: 'off'}}]\n"
    )
    lines = simulate(CONFIG, load_scenario(path), T0).lines
    assert max(line.at for line in lines) == timedelta(minutes=1)
