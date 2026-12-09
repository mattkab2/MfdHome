"""Reloading the config while serving: what carries over, and the file watch."""

import asyncio
import json
import logging
import shutil
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient

from mfdhome.config import ConfigError, load_config, stand_in_config
from mfdhome.model import snapshot_from_ha_states
from mfdhome.server.app import create_app, fingerprint, initial_config, watch_config
from mfdhome.server.runtime import Runtime
from tests.support import CONFIG, FIXTURES

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
type ClientFactory = Callable[[web.Application], Awaitable[TestClient[Any, Any]]]

BATTERY_LOW = """  - id: battery_low
    severity: caution
    system: BATT
    message: BATTERY LOW
    short: LOW
    when: [{entity: sensor.battery_soc, le: 25}]
"""


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return Path(shutil.copytree(CONFIG, tmp_path / "config"))


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def drop_battery_low(config: Path) -> None:
    edit(config / "alerts.yaml", BATTERY_LOW, "")
    edit(
        config / "pages" / "electrical.yaml",
        "[battery_low, battery_critical]",
        "[battery_critical]",
    )


def islanded(config: Path) -> Runtime:
    runtime = Runtime(load_config(config))
    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())
    runtime.update(snapshot_from_ha_states(items), T0)
    return runtime


def test_reload_keeps_what_still_applies(config: Path) -> None:
    runtime = islanded(config)
    assert "battery_low" in runtime.board
    runtime.select("workshop", "log")
    runtime.select("main_floor", "electrical")
    runtime.locked["workshop"] = True
    assert runtime.samples is not None
    soc = runtime.samples.mean("sensor.battery_soc", T0, T0)
    signature = runtime.signature("main_floor")

    drop_battery_low(config)
    edit(
        config / "displays.yaml", "pages: [status, electrical, log]", "pages: [status, electrical]"
    )
    runtime.reload(load_config(config))

    assert runtime.version == 1 and runtime.signature("main_floor") != signature
    assert runtime.selected["workshop"] == "status"  # the log is no longer offered
    assert runtime.locked["workshop"]
    assert runtime.selected["main_floor"] == "electrical"
    assert runtime.samples.mean("sensor.battery_soc", T0, T0) == soc
    assert "grid_lost" in runtime.board
    runtime.update(runtime.state, T0)
    assert "battery_low" not in runtime.board  # gone at the next update, as on a restart


def test_fingerprint_skips_hidden_folders(config: Path) -> None:
    before = fingerprint(config)
    (config / ".git").mkdir()
    (config / ".git" / "HEAD").write_text("ref\n")
    assert fingerprint(config) == before
    (config / "pages" / "extra.yaml").write_text("# new\n")
    assert fingerprint(config) != before


async def test_watch_reloads_and_keeps_serving_through_a_bad_config(
    aiohttp_client: ClientFactory, config: Path, caplog: pytest.LogCaptureFixture
) -> None:
    runtime = islanded(config)
    app = create_app(runtime, clock=lambda: T0)
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/display/workshop/ws")
    await ws.receive_json()  # the first frame
    changed = asyncio.Event()
    pulls: list[int] = []
    task = asyncio.create_task(
        watch_config(
            app["hub"], config, changed, every=0.01, pull=lambda: pulls.append(1), pull_every=0.01
        )
    )
    try:
        await asyncio.sleep(0.05)  # the watch has taken its first look
        drop_battery_low(config)
        assert await asyncio.wait_for(ws.receive_json(), 2) == {"type": "reload"}
        assert runtime.version == 1 and changed.is_set() and pulls

        with caplog.at_level(logging.ERROR):
            (config / "displays.yaml").write_text("displays: [not, a, mapping]\n")
            for _ in range(100):
                await asyncio.sleep(0.01)
                if "config not reloaded" in caplog.text:
                    break
        assert "config not reloaded" in caplog.text
        assert runtime.version == 1  # still serving the last good config
        assert "workshop" in runtime.config.displays
    finally:
        task.cancel()
        await ws.close()


def break_page(config: Path) -> None:
    edit(config / "pages" / "electrical.yaml", "title: Electrical", "title: Electrical\nsize: big")


def test_a_config_that_does_not_load_gets_a_stand_in(config: Path) -> None:
    break_page(config)
    stand_in = initial_config(config)
    assert stand_in.problem is not None and stand_in.alerts.alerts == ()
    assert set(stand_in.displays) == {"workshop", "hallway", "main_floor"}
    assert set(stand_in.pages) == {"status", "electrical", "log"}
    svg = Runtime(stand_in).render("workshop")
    assert "CONFIG ERROR" in svg and "pages/electrical.yaml:" in svg  # relative to the config
    assert str(config) not in svg


def test_a_stand_in_without_a_displays_file_that_loads_has_no_displays(config: Path) -> None:
    (config / "displays.yaml").write_text("displays: {workshop: {theme: nope}}\n")
    break_page(config)
    assert initial_config(config).displays == {}
    with pytest.raises(ConfigError, match="no such config directory"):
        load_config(config / "missing")
    assert initial_config(config / "missing").problem is not None


def test_a_long_list_of_problems_is_cut_short(config: Path) -> None:
    for i in range(30):
        (config / "pages" / f"bad{i}.yaml").write_text("page: [\n")
    page = stand_in_config(config, _error(config)).pages["status"]
    assert len(page.elements) == 2 + 15
    assert "more lines in the server log" in page.elements[-1].text  # type: ignore[union-attr]


def _error(config: Path) -> ConfigError:
    with pytest.raises(ConfigError) as caught:
        load_config(config)
    return caught.value


def test_the_board_waits_under_a_stand_in(config: Path) -> None:
    runtime = islanded(config)
    board = dict(runtime.board)
    break_page(config)
    runtime.reload(initial_config(config))
    runtime.update(runtime.state, T0)
    assert runtime.board == board  # no alerts defined, but nothing cleared or dropped


async def test_the_server_comes_up_on_a_bad_config_until_it_loads(
    aiohttp_client: ClientFactory, config: Path, caplog: pytest.LogCaptureFixture
) -> None:
    break_page(config)
    runtime = Runtime(initial_config(config))
    app = create_app(runtime, clock=lambda: T0)
    client = await aiohttp_client(app)
    index = await (await client.get("/")).text()
    assert "Config error" in index and "electrical.yaml" in index
    image = await client.get("/display/main_floor.png")
    assert image.status == 200 and image.content_type == "image/png"
    ws = await client.ws_connect("/display/workshop/ws")
    assert "CONFIG ERROR" in (await ws.receive_json())["svg"]
    changed = asyncio.Event()
    task = asyncio.create_task(watch_config(app["hub"], config, changed, every=0.01))
    try:
        await asyncio.sleep(0.05)
        with caplog.at_level(logging.ERROR):
            edit(config / "pages" / "electrical.yaml", "size: big", "sizes: big")
            assert await asyncio.wait_for(ws.receive_json(), 2) == {"type": "reload"}
        assert "still does not load" in caplog.text
        assert runtime.config.problem is not None and "sizes:" in str(runtime.config.problem)

        edit(config / "pages" / "electrical.yaml", "\nsizes: big", "")
        assert await asyncio.wait_for(ws.receive_json(), 2) == {"type": "reload"}
        assert runtime.config.problem is None and runtime.version == 2
        assert "battery_low" in runtime.config.alerts.by_id()
    finally:
        task.cancel()
        await ws.close()
