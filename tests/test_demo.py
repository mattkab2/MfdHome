"""The demo: a scenario's clock (speed, advance), buttons, reset and captions, the
/demo page, serving a scenario end to end, the CLI's demo options and the relay."""

import asyncio
import socket
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from mfdhome import cli
from mfdhome.config import ConfigError, load_config
from mfdhome.config.load import load_scenario
from mfdhome.model.state import EntityState
from mfdhome.server.app import create_app, serve
from mfdhome.server.relay import relay
from mfdhome.server.runtime import Runtime
from mfdhome.simulate import simulate
from mfdhome.sources.scenario import Button, Scenario, ScenarioSource, Step
from tests.fake_ha import TOKEN, FakeHA
from tests.support import T0

type ClientFactory = Callable[[web.Application], Awaitable[TestClient[Any, Any]]]
type ServerFactory = Callable[[Any], Awaitable[TestServer]]

EXAMPLES = Path(__file__).parent.parent / "examples"
CONFIG = EXAMPLES / "config"
DEMO = EXAMPLES / "demo" / "demo.yaml"


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def on(state: str) -> EntityState:
    return EntityState(state)


def source(scenario: Scenario, speed: float = 1.0) -> tuple[ScenarioSource, FakeTime]:
    clock = FakeTime()
    return ScenarioSource(scenario, speed, T0, clock), clock


def test_the_clock_runs_at_speed_and_jumps_on_advance() -> None:
    steps = (Step(timedelta(seconds=10), {"s.a": on("1")}, advance=timedelta(hours=1)),)
    played, time = source(Scenario({"s.a": EntityState("0", reported=T0)}, steps), speed=10)
    assert played.snapshot["s.a"].reported is None  # report times dropped: nothing ages
    time.now = 0.5  # 5 s of scenario
    played.apply()
    assert played.clock() == T0 + timedelta(seconds=5) and played.snapshot["s.a"].state == "0"
    time.now = 1.0
    played.apply()
    assert played.snapshot["s.a"].state == "1"
    assert played.clock() == T0 + timedelta(hours=1, seconds=10)


def test_buttons_captions_acks_and_reset() -> None:
    button = Button(
        "DOOR",
        (
            Step(timedelta(0), {"s.door": on("on")}, caption="Door open"),
            Step(timedelta(seconds=2), ack="banner", by="demo", caption=""),
        ),
    )
    played, time = source(Scenario({"s.door": on("off")}, actions={"door": button}))
    acks: list[Step] = []
    played.on_step = acks.append
    played.apply()
    assert not played.press("nope")
    time.now = 3.0
    assert played.press("door")
    played.apply()
    assert (played.snapshot["s.door"].state, played.caption) == ("on", "Door open")
    assert played._next() == timedelta(seconds=5)
    time.now = 5.0
    played.apply()
    assert played.caption is None and [s.ack for s in acks] == ["banner"]
    played.reset()
    assert played.snapshot["s.door"].state == "off" and played._next() is None
    assert played.clock() == T0 + timedelta(seconds=5)  # never backwards


def test_a_looping_scenario_plays_every_pass() -> None:
    steps = (Step(timedelta(0), {"s.a": on("0")}), Step(timedelta(seconds=30), {"s.a": on("1")}))
    played, time = source(Scenario({}, steps, loop=timedelta(minutes=1)))
    played.apply()
    assert played._next() == timedelta(seconds=30)
    time.now = 45.0
    played.apply()
    assert played._next() == timedelta(seconds=60)
    time.now = 61.0
    played.apply()
    assert played.snapshot["s.a"].state == "0" and played._next() == timedelta(seconds=90)


def test_speed_must_be_positive() -> None:
    with pytest.raises(ValueError, match="above 0"):
        ScenarioSource(Scenario(), speed=0)


def test_a_scenario_with_actions_does_not_loop(tmp_path: Path) -> None:
    path = tmp_path / "s.yaml"
    path.write_text("loop: 1m\nactions: {a: {steps: [{at: 0s, advance: 1m}]}}\n")
    with pytest.raises(ConfigError, match="doesn't 'loop'"):
        load_scenario(path)


def test_advance_in_a_simulation(tmp_path: Path) -> None:
    path = tmp_path / "s.yaml"
    path.write_text(
        f"states: {EXAMPLES / 'scenarios' / 'house_normal.json'}\n"
        "steps:\n"
        "  - {at: 0s, set: {binary_sensor.front_door: 'on'}}\n"
        "  - {at: 10s, advance: 10m}\n"  # front_door_open: an advisory after 10 minutes
        "expect: [{at: 10s, lit: [front_door_open]}]\n"
    )
    assert simulate(load_config(CONFIG), load_scenario(path), T0).failures == 0


@pytest.mark.parametrize("name", list(load_scenario(DEMO).actions))
def test_every_demo_button_plays(name: str) -> None:
    demo = load_scenario(DEMO)
    played = simulate(load_config(CONFIG), replace(demo, steps=demo.actions[name].steps), T0)
    assert any("RAISED" in line.text for line in played.lines)


def test_the_network_story_lights_one_alert() -> None:
    demo = load_scenario(DEMO)
    story = replace(demo, steps=demo.actions["network_story"].steps)
    raised = [
        ln.text for ln in simulate(load_config(CONFIG), story, T0).lines if "RAISED" in ln.text
    ]
    assert raised == ["RAISED    CAUTION  switch_offline.shop: SWITCH OFFLINE: SHOP"]


async def test_demo_page_buttons_and_reset(aiohttp_client: ClientFactory) -> None:
    played, _ = source(load_scenario(DEMO))
    runtime = Runtime(load_config(CONFIG))
    client = await aiohttp_client(create_app(runtime, clock=played.clock, scenario=played))
    page = await (await client.get("/demo")).text()
    assert "STORY GRID OUTAGE" in page and "post('action/grid_story')" in page
    assert 'src="/display/workshop"' in page and "aspect-ratio" in page
    assert (await client.post("/demo/action/grid_loss")).status == 204
    assert (await client.post("/demo/action/nope")).status == 404
    runtime.update(played.snapshot, played.clock())
    runtime.caption = "x"
    assert (await client.post("/demo/reset")).status == 204
    assert runtime.board == {} and runtime.caption is None


async def test_no_demo_page_without_a_scenario(aiohttp_client: ClientFactory) -> None:
    client = await aiohttp_client(create_app(Runtime(load_config(CONFIG))))
    assert (await client.get("/demo")).status == 404
    assert (await client.post("/demo/reset")).status == 404


def test_a_caption_draws_across_the_top_and_redraws_panels() -> None:
    runtime = Runtime(load_config(CONFIG))
    runtime.update({}, T0)
    before = runtime.signature("main_floor")
    runtime.caption = "The grid goes down"
    svg = runtime.render("workshop")
    assert '<g id="caption">' in svg and "The grid goes down" in svg
    assert runtime.signature("main_floor") != before


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


async def test_serving_a_scenario_acknowledges_and_captions(tmp_path: Path) -> None:
    played = ScenarioSource(load_scenario(DEMO), speed=50)
    port = free_port()
    task = asyncio.create_task(serve(str(CONFIG), source=played, host="127.0.0.1", port=port))
    try:
        async with aiohttp.ClientSession(f"http://127.0.0.1:{port}") as http:
            for _ in range(100):
                try:
                    await http.post("/demo/action/grid_story")
                    break
                except aiohttp.ClientConnectionError:
                    await asyncio.sleep(0.02)

            async def page_with(text: str) -> str:
                for _ in range(200):
                    page = await (await http.get("/display/workshop")).text()
                    if text in page:
                        return page
                    await asyncio.sleep(0.02)
                raise AssertionError(f"{text!r} never shown")

            await page_with("Four hours later the battery is low")  # 16 s in, 4 h on
            await page_with("BATTERY ")  # LOW (or CRITICAL already) in the banner
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert not (tmp_path / "var").exists()  # an offline board stays in memory


def test_cli_demo_options(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, object]]] = []

    async def fake_serve(config: str, *args: object, **kwargs: object) -> None:
        calls.append((config, kwargs))

    monkeypatch.setattr(cli, "serve", fake_serve)
    assert cli.main(["serve", "--demo", "--speed", "2"]) == 0
    [(config, kwargs)] = calls
    assert config == str(CONFIG) and kwargs["board_path"] is None and not kwargs["events"]
    played = kwargs["source"]
    assert isinstance(played, ScenarioSource) and played.speed == 2 and played.scenario.actions
    with pytest.raises(SystemExit, match="give no config"):
        cli.main(["serve", str(CONFIG), "--demo"])
    with pytest.raises(SystemExit, match="give --scenario"):
        cli.main(["serve", str(CONFIG), "--freeze"])
    assert cli.main(["serve", "--demo", "--speed", "0"]) == 1


async def test_freeze_starts_from_home_assistant(
    aiohttp_server: ServerFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    ha = FakeHA([{"entity_id": "binary_sensor.grid_connected", "state": "off"}])
    server = await aiohttp_server(ha.app())
    monkeypatch.setenv("HA_URL", str(server.make_url("")))
    monkeypatch.setenv("HA_TOKEN", TOKEN)
    frozen = await asyncio.to_thread(cli.frozen_states, str(CONFIG))
    assert frozen["binary_sensor.grid_connected"].state == "off"


async def test_relay_forwards_both_ways() -> None:
    async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"echo " + await reader.readline())
        await writer.drain()
        writer.close()

    upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
    up_port = upstream.sockets[0].getsockname()[1]
    port = free_port()
    forward = await relay("127.0.0.1", up_port, "127.0.0.1", port)
    async with upstream, forward:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"hello\n")
        await writer.drain()
        assert await reader.read() == b"echo hello\n"
        writer.close()


def test_a_scenario_starts_as_of_its_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, object]] = []

    async def fake_serve(config: str, *args: object, **kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(cli, "serve", fake_serve)
    dump = tmp_path / "dump.json"
    dump.write_text(
        '[{"entity_id": "s.a", "state": "1", "last_reported": "2026-12-11T21:00:00+00:00"}]'
    )
    (tmp_path / "s.yaml").write_text("states: dump.json\n")
    assert cli.main(["serve", str(CONFIG), "--scenario", str(tmp_path / "s.yaml")]) == 0
    played = calls[0]["source"]
    assert isinstance(played, ScenarioSource)
    # a sensor's last_seen in the dump isn't judged against today's clock
    assert played.clock() - datetime(2026, 12, 11, 21, tzinfo=UTC) < timedelta(minutes=1)
