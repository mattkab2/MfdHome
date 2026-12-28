"""The display server: pages, live frames, keys, acknowledgement and PNG snapshots."""

import asyncio
import io
import json
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient
from PIL import Image, ImageChops

from mfdhome.config import load_config
from mfdhome.mfd import Phase
from mfdhome.model import StateSnapshot, snapshot_from_ha_states
from mfdhome.model.state import EntityState
from mfdhome.render.panels import PANELS
from mfdhome.render.raster import rasterize
from mfdhome.server.app import create_app, refresh_loop
from mfdhome.server.images import stamp_text, window_text
from mfdhome.server.runtime import Runtime
from mfdhome.server.store import BoardStore
from tests.support import CONFIG, FIXTURES, image_colors

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
type ClientFactory = Callable[[web.Application], Awaitable[TestClient[Any, Any]]]


def islanded() -> Runtime:
    runtime = Runtime(load_config(CONFIG))
    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())
    runtime.update(snapshot_from_ha_states(items), T0)
    return runtime


async def test_pages(aiohttp_client: ClientFactory) -> None:
    client = await aiohttp_client(create_app(islanded(), clock=lambda: T0))
    index = await client.get("/")
    assert '<a href="/display/workshop">workshop</a>' in await index.text()
    page = await client.get("/display/workshop")
    html = await page.text()
    assert page.status == 200 and '<body data-display="workshop">' in html
    assert 'data-page="status"' in html and "background: #1d2021" in html
    assert "height: 100vh; height: 100dvh" in html  # clear of a phone's address bar
    assert (await client.get("/display/nope")).status == 404
    js = await client.get("/static/client.js")
    assert "function patch" in await js.text()


async def test_display_token(aiohttp_client: ClientFactory) -> None:
    client = await aiohttp_client(create_app(islanded(), display_token="s3cret"))
    assert (await client.get("/display/workshop")).status == 401
    assert (await client.get("/display/workshop?token=wrong")).status == 401
    assert (await client.get("/display/workshop?token=s3cret")).status == 200
    assert (
        'href="/display/hallway?token=s3cret"' in await (await client.get("/?token=s3cret")).text()
    )


async def test_live_frames_ack_and_keys(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    client = await aiohttp_client(create_app(runtime, clock=lambda: T0))
    workshop = await client.ws_connect("/display/workshop/ws")
    hallway = await client.ws_connect("/display/hallway/ws")
    first = await workshop.receive_json()
    assert 'data-ack="grid_lost grid_exporting"' in first["svg"]  # the GRID tile's alerts
    assert 'id="banner"' in first["svg"] and "GRID POWER LOST" in first["svg"]
    await hallway.receive_json()

    await workshop.send_json({"type": "ack", "alerts": ["grid_lost", "grid_exporting"]})
    after = await workshop.receive_json()
    assert runtime.board["grid_lost"].phase is Phase.ACTIVE_ACKED
    assert runtime.board["grid_lost"].acked_by == "workshop"
    assert "BATTERY LOW" in after["svg"]  # the banner moves on to the next alert
    assert "BATTERY LOW" in (await hallway.receive_json())["svg"]  # house-wide

    await workshop.send_json({"type": "ack", "target": "banner"})
    final = await workshop.receive_json()
    assert '<g id="banner"><g>' in final["svg"]  # quiet now: names the acknowledged loss
    assert "GRID POWER LOST" in final["svg"]

    await workshop.send_json({"type": "select", "page": "electrical"})  # not a message type
    await workshop.send_json({"type": "key", "key": "4"})  # NEXT
    selected = await workshop.receive_json()  # the only frame: select did nothing
    assert 'data-page="electrical"' in selected["svg"]
    await hallway.send_json({"type": "key", "key": "4"})  # the mirror has one page
    await workshop.close()
    await hallway.close()
    assert runtime.selected["hallway"] == "electrical"


async def test_refresh_loop_feeds_runtime(aiohttp_client: ClientFactory, tmp_path: Path) -> None:
    runtime = Runtime(load_config(CONFIG), BoardStore(tmp_path / "board.json"))
    app = create_app(runtime, clock=lambda: T0)
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/display/workshop/ws")
    assert 'id="banner"' not in (await ws.receive_json())["svg"]
    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())
    changed = asyncio.Event()
    task = asyncio.create_task(
        refresh_loop(app["hub"], lambda: snapshot_from_ha_states(items), changed, settle=0)
    )
    changed.set()
    frame = await asyncio.wait_for(ws.receive_json(), 2)
    task.cancel()
    assert "GRID POWER LOST" in frame["svg"]
    assert (tmp_path / "board.json").exists()  # board persisted
    await ws.close()


async def test_keys_and_lock_enforcement(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    client = await aiohttp_client(create_app(runtime, clock=lambda: T0))
    ws = await client.ws_connect("/display/workshop/ws")
    await ws.receive_json()
    await ws.send_json({"type": "key", "key": "4"})  # NEXT
    assert 'data-page="electrical"' in (await ws.receive_json())["svg"]
    await ws.send_json({"type": "key", "key": "3"})  # LOCK
    assert ">LOCKED<" in (await ws.receive_json())["svg"]
    # While locked: keys and acknowledgements are all ignored.
    for message in (
        {"type": "key", "key": "2"},  # ALERTS
        {"type": "ack", "target": "banner"},
        {"type": "ack", "alerts": ["grid_lost"]},
        {"type": "ack", "alerts": "grid_lost"},  # not a list: ignored even unlocked
    ):
        await ws.send_json(message)
    await ws.send_json({"type": "key", "key": "3"})  # unlock
    unlocked = await ws.receive_json()  # the only frame since locking
    assert ">LOCK<" in unlocked["svg"] and 'data-page="electrical"' in unlocked["svg"]
    assert runtime.board["grid_lost"].phase is Phase.ACTIVE_UNACKED
    await ws.close()


async def test_ack_key_is_house_wide(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    client = await aiohttp_client(create_app(runtime, clock=lambda: T0))
    workshop = await client.ws_connect("/display/workshop/ws")
    hallway = await client.ws_connect("/display/hallway/ws")
    await workshop.receive_json()
    await hallway.receive_json()
    await workshop.send_json({"type": "key", "key": "2"})  # ACK on the alerts page
    assert "BATTERY LOW" in (await workshop.receive_json())["svg"]
    assert "BATTERY LOW" in (await hallway.receive_json())["svg"]  # banner moved on everywhere
    assert runtime.board["grid_lost"].acked_by == "workshop"
    await workshop.close()
    await hallway.close()


class Clock:
    """A settable clock."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


async def test_panel_png_and_change_detection(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    clock = Clock(T0)
    client = await aiohttp_client(create_app(runtime, clock=clock))
    first = await client.get("/display/main_floor.png")
    assert first.status == 200 and first.content_type == "image/png"
    png = await first.read()
    image = Image.open(io.BytesIO(png))
    assert image.size == (800, 480)
    assert image_colors(image) <= {"#000000", "#ffffff"}  # the mono panel
    etag = first.headers["ETag"]

    # Nothing changed: same image, and a conditional request costs nothing.
    clock.now = T0 + timedelta(minutes=5)
    again = await client.get("/display/main_floor.png")
    assert again.headers["ETag"] == etag and await again.read() == png
    unchanged = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert unchanged.status == 304 and unchanged.headers["ETag"] == etag

    # A page change is new content, stamped with the time it happened.
    assert (await client.post("/display/main_floor/key/4")).status == 204  # NEXT
    assert runtime.selected["main_floor"] == "electrical"
    changed = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert changed.status == 200 and changed.headers["ETag"] != etag
    assert client.app["hub"].images.changed_at("main_floor") == clock.now


async def test_panel_qoi_is_the_same_image(aiohttp_client: ClientFactory) -> None:
    client = await aiohttp_client(create_app(islanded(), clock=Clock(T0)))
    png = await client.get("/display/main_floor.png")
    qoi = await client.get("/display/main_floor.qoi")
    assert qoi.status == 200 and qoi.content_type == "image/qoi"
    assert qoi.headers["ETag"] == png.headers["ETag"]
    pixels = Image.open(io.BytesIO(await qoi.read())).convert("RGB").tobytes()
    assert pixels == Image.open(io.BytesIO(await png.read())).convert("RGB").tobytes()
    # New images, those rendered ahead too, are encoded only as the device last asked.
    await client.post("/display/main_floor/key/4")
    qoi = await client.get("/display/main_floor.qoi")
    images = client.app["hub"].images
    assert await images.ready("main_floor")
    assert all(set(a.image._encoded) == {"qoi"} for a in images._ahead["main_floor"].values())
    etag = qoi.headers["ETag"]
    again = await client.get("/display/main_floor.qoi", headers={"If-None-Match": etag})
    assert again.status == 304
    assert (await client.get("/display/main_floor.bmp")).status == 404


async def test_panel_routes_reject_bad_requests(aiohttp_client: ClientFactory) -> None:
    client = await aiohttp_client(create_app(islanded(), display_token="s3cret"))
    assert (await client.get("/display/main_floor.png")).status == 401
    assert (await client.post("/display/main_floor/key/4")).status == 401
    assert (await client.get("/display/main_floor.png?token=s3cret")).status == 200
    assert (await client.get("/display/workshop.png?token=s3cret")).status == 404  # no panel
    assert (await client.get("/display/nope.png?token=s3cret")).status == 404
    assert (await client.post("/display/main_floor/key/eject?token=s3cret")).status == 404
    assert (await client.post("/display/main_floor/key/next?token=s3cret")).status == 404


async def test_panel_touch_acknowledges_what_it_lands_on(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    client = await aiohttp_client(create_app(runtime, clock=Clock(T0)))
    assert (await client.post("/display/main_floor/touch/400/200")).status == 204  # no image yet
    first = await client.get("/display/main_floor.png")
    etag = first.headers["ETag"]
    touched = client.app["hub"].images.touch("main_floor")
    assert touched is not None
    grid = next(z for z in touched.zones if "grid_lost" in z.alerts)  # the GRID system tile
    banner = next(z for z in touched.zones if z.banner)
    pending = [a for a, s in runtime.board.items() if s.phase is Phase.ACTIVE_UNACKED]
    assert "grid_lost" in pending and len(pending) > 1

    assert (await client.post("/display/main_floor/touch/2/2")).status == 204  # a miss
    assert runtime.board["grid_lost"].phase is Phase.ACTIVE_UNACKED
    at = f"{round(grid.box.cx * 0.8)}/{round(grid.box.cy * 0.8)}"  # 800 x 480: 0.8 px a unit
    assert (await client.post(f"/display/main_floor/touch/{at}")).status == 204
    assert runtime.board["grid_lost"].phase is Phase.ACTIVE_ACKED
    redrawn = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert redrawn.status == 200  # an acknowledgement redraws at the next poll

    left = [a for a, s in runtime.board.items() if s.phase is Phase.ACTIVE_UNACKED]
    at = f"{round(banner.box.cx * 0.8)}/{round(banner.box.cy * 0.8)}"
    await client.post(f"/display/main_floor/touch/{at}")  # the banner: its alert
    assert (
        len([a for a, s in runtime.board.items() if s.phase is Phase.ACTIVE_UNACKED])
        == len(left) - 1
    )
    assert (await client.post("/display/main_floor/touch/1/x")).status == 404
    assert (await client.post("/display/workshop/touch/1/1")).status == 404  # no panel


async def test_a_touch_on_a_drawn_key_presses_it(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    client = await aiohttp_client(create_app(runtime, clock=Clock(T0)))
    await client.get("/display/main_floor.png")

    async def touch(x: int) -> None:  # 800 x 480: keys are 80 x 32 px along the bottom
        assert (await client.post(f"/display/main_floor/touch/{x}/465")).status == 204
        await client.get("/display/main_floor.png")

    await touch(760)  # NEXT
    assert runtime.selected["main_floor"] == "electrical"
    await touch(680)  # LOCK
    assert runtime.locked["main_floor"]
    await touch(40)  # PREV, while locked
    assert runtime.selected["main_floor"] == "electrical"
    await touch(680)
    await touch(40)
    assert not runtime.locked["main_floor"] and runtime.selected["main_floor"] == "status"


async def test_panel_keys_respect_the_lock(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    client = await aiohttp_client(create_app(runtime, clock=lambda: T0))
    await client.post("/display/main_floor/key/3")  # LOCK
    await client.post("/display/main_floor/key/4")
    assert runtime.locked["main_floor"] and runtime.selected["main_floor"] == "status"
    await client.post("/display/main_floor/key/3")
    await client.post("/display/main_floor/key/4")
    assert runtime.selected["main_floor"] == "electrical"


async def test_panel_key_press_is_served_from_a_page_rendered_ahead(
    aiohttp_client: ClientFactory,
) -> None:
    runtime = islanded()
    clock = Clock(T0)
    client = await aiohttp_client(create_app(runtime, clock=clock))
    images = client.app["hub"].images
    await client.get("/display/main_floor.png")
    assert await images.ready("main_floor") == [
        "log",  # PREV
        "electrical",  # NEXT (2 is ACK)
        "status",  # LOCK: this page, locked
    ]

    # NEXT a minute later: the page as rendered then, stamped then, no new render.
    clock.now = T0 + timedelta(minutes=1)
    await client.post("/display/main_floor/key/4")
    shown = await client.get("/display/main_floor.png")
    assert images.changed_at("main_floor") == T0
    display = runtime.config.displays["main_floor"]
    svg = runtime.render("main_floor", stamp_text(T0, display.average), now=T0)
    assert await shown.read() == rasterize(svg, PANELS["mono"], "#ffffff")
    assert await images.ready("main_floor") == ["status", "log", "electrical"]


async def test_locking_a_panel_changes_only_its_key(aiohttp_client: ClientFactory) -> None:
    runtime = islanded()
    clock = Clock(T0)
    client = await aiohttp_client(create_app(runtime, clock=clock))
    images = client.app["hub"].images

    async def shown() -> Image.Image:
        response = await client.get("/display/main_floor.png")
        return Image.open(io.BytesIO(await response.read())).convert("L")

    await client.post("/display/main_floor/key/4")  # electrical, which shows measurements
    unlocked = await shown()
    await images.ready("main_floor")

    # New readings and two minutes on: neither shows until the page's own refresh.
    clock.now = T0 + timedelta(minutes=2)
    load = runtime.state["sensor.load_power"]
    more = replace(load, state=str(float(load.state) + 900))
    runtime.state = {**runtime.state, "sensor.load_power": more}
    await client.post("/display/main_floor/key/3")
    locked = await shown()
    changed = ImageChops.difference(unlocked, locked).getbbox()
    assert changed is not None
    left, top, right, bottom = changed  # 800 x 480: 0.8 px a unit, key 3 from 800 to 900
    assert left >= 639 and right <= 721 and top >= 447 and bottom <= 480
    assert images.changed_at("main_floor") == T0

    assert await images.ready("main_floor") == ["electrical"]  # locked: only unlocking
    await client.post("/display/main_floor/key/3")
    assert ImageChops.difference(unlocked, await shown()).getbbox() is None

    clock.now = T0 + timedelta(minutes=6)  # past the refresh, counted from the page's render
    await client.post("/display/main_floor/key/3")
    await shown()
    assert images.changed_at("main_floor") == clock.now


async def test_panel_key_press_waits_for_a_page_still_being_rendered_ahead(
    aiohttp_client: ClientFactory,
) -> None:
    clock = Clock(T0)
    client = await aiohttp_client(create_app(islanded(), clock=clock))
    await client.get("/display/main_floor.png")
    clock.now = T0 + timedelta(minutes=1)
    await client.post("/display/main_floor/key/4")
    await client.get("/display/main_floor.png")
    assert client.app["hub"].images.changed_at("main_floor") == T0


async def test_panel_renders_anew_when_a_page_rendered_ahead_no_longer_fits(
    aiohttp_client: ClientFactory,
) -> None:
    runtime = islanded()
    clock = Clock(T0)
    client = await aiohttp_client(create_app(runtime, clock=clock))
    images = client.app["hub"].images
    await client.get("/display/main_floor.png")
    await images.ready("main_floor")

    # An acknowledgement since: the alert board differs from the one rendered ahead.
    clock.now = T0 + timedelta(minutes=1)
    assert runtime.acknowledge("tester", clock.now)
    await client.post("/display/main_floor/key/4")
    await client.get("/display/main_floor.png")
    assert images.changed_at("main_floor") == clock.now
    await images.ready("main_floor")

    # Older than the display's refresh (5 minutes).
    clock.now = T0 + timedelta(minutes=7)
    await client.post("/display/main_floor/key/4")
    await client.get("/display/main_floor.png")
    assert images.changed_at("main_floor") == clock.now


def test_stamp_uses_local_time() -> None:
    assert stamp_text(T0) == f"AS OF {T0.astimezone():%H:%M}"


def test_stamp_names_the_averaging_window() -> None:
    local = f"{T0.astimezone():%H:%M}"
    assert stamp_text(T0, timedelta(minutes=5)) == f"AVG 5M\nAS OF {local}"
    assert [window_text(timedelta(seconds=s)) for s in (30, 90, 120, 3600)] == [
        "30S",
        "90S",
        "2M",
        "1H",
    ]


def load_at(power: str) -> StateSnapshot:
    attributes = {"state_class": "measurement", "unit_of_measurement": "W"}
    return snapshot_from_ha_states(
        [{"entity_id": "sensor.load_power", "state": power, "attributes": attributes}]
    )


async def test_panel_renders_averages_when_fetched(aiohttp_client: ClientFactory) -> None:
    runtime = Runtime(load_config(CONFIG))
    runtime.select("main_floor", "electrical")
    runtime.update(load_at("500"), T0)
    clock = Clock(T0 + timedelta(minutes=5))
    client = await aiohttp_client(create_app(runtime, clock=clock))
    first = await client.get("/display/main_floor.png")
    etag = first.headers["ETag"]
    images = client.app["hub"].images
    assert images.changed_at("main_floor") == clock.now

    # A kettle comes on. Live displays see it at once; the panel only when it
    # next fetches, and then as part of its five-minute average.
    clock.now = T0 + timedelta(minutes=5, seconds=10)
    runtime.update(load_at("3000"), clock.now)
    await client.app["hub"].push()
    assert images.changed_at("main_floor") == T0 + timedelta(minutes=5)  # not rendered on push
    clock.now = T0 + timedelta(minutes=5, seconds=40)
    assert ">750 W<" in runtime.render("main_floor", now=clock.now)  # 30 s of 3 kW in 5 min
    clock.now = T0 + timedelta(minutes=10)  # its next redraw: the refresh has passed
    second = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert second.status == 200 and images.changed_at("main_floor") == clock.now


async def test_panel_redraws_are_paced_but_alerts_come_at_once(
    aiohttp_client: ClientFactory,
) -> None:
    runtime = islanded()
    runtime.select("main_floor", "electrical")
    clock = Clock(T0)
    client = await aiohttp_client(create_app(runtime, clock=clock))
    etag = (await client.get("/display/main_floor.png")).headers["ETag"]
    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())

    # A measurement changes: the device, polling every 30 s, keeps its image.
    for item in items:
        if item["entity_id"] == "sensor.load_power":
            item["state"] = str(float(item["state"]) + 900)
    clock.now = T0 + timedelta(seconds=30)
    runtime.update(snapshot_from_ha_states(items), clock.now)
    polled = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert polled.status == 304

    # An acknowledgement (like a new or cleared alert) is drawn at the next poll.
    clock.now = T0 + timedelta(seconds=60)
    assert runtime.acknowledge("tester", clock.now)
    acked = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert acked.status == 200 and acked.headers["ETag"] != etag
    etag = acked.headers["ETag"]

    # Otherwise the next redraw waits for the refresh (5 minutes after the last).
    clock.now = T0 + timedelta(minutes=5)
    early = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert early.status == 304
    clock.now = T0 + timedelta(minutes=6)
    due = await client.get("/display/main_floor.png", headers={"If-None-Match": etag})
    assert due.status == 200


async def test_panel_warns_only_when_the_device_polls_too_slowly(
    aiohttp_client: ClientFactory, caplog: pytest.LogCaptureFixture
) -> None:
    clock = Clock(T0)
    client = await aiohttp_client(create_app(islanded(), clock=clock))
    for minute in range(8):  # every minute: fine, the server paces redraws
        clock.now = T0 + timedelta(minutes=minute)
        await client.get("/display/main_floor.png")
    assert not [r for r in caplog.records if r.levelname == "WARNING"]
    for step in range(1, 8):  # every 11 minutes, but the display's refresh is 5 minutes
        clock.now = T0 + timedelta(minutes=7 + 11 * step)
        await client.get("/display/main_floor.png")
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert warnings == [
        "display main_floor fetches about every 660s, but its refresh is 300s;"
        " poll at least that often (more often is fine: the server paces redraws)"
    ]


@pytest.fixture
def lcd_panel(tmp_path: Path) -> Runtime:
    """The islanded house on a color LCD without a browser, redrawn every second."""
    config_dir = Path(shutil.copytree(CONFIG, tmp_path / "config"))
    (config_dir / "displays.yaml").write_text(
        "displays:\n  door: {theme: lcd, size: [800, 480], pages: [electrical, status, log],"
        " panel: rgb, refresh: 1s}\n"
    )
    runtime = Runtime(load_config(config_dir))
    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())
    runtime.update(snapshot_from_ha_states(items), T0)
    return runtime


async def test_color_lcd_shows_live_values_every_second(
    aiohttp_client: ClientFactory, lcd_panel: Runtime
) -> None:
    clock = Clock(T0)
    client = await aiohttp_client(create_app(lcd_panel, clock=clock))
    first = await client.get("/display/door.qoi")
    assert first.status == 200
    image = Image.open(io.BytesIO(await first.read()))
    assert image.size == (800, 480) and len(image_colors(image)) > 16
    etag = first.headers["ETag"]

    clock.now = T0 + timedelta(seconds=1)  # nothing changed
    same = await client.get("/display/door.qoi", headers={"If-None-Match": etag})
    assert same.status == 304

    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())
    for item in items:
        if item["entity_id"] == "sensor.load_power":
            item["state"] = str(float(item["state"]) + 900)
    lcd_panel.update(snapshot_from_ha_states(items), clock.now)
    early = await client.get("/display/door.qoi", headers={"If-None-Match": etag})
    assert early.status == 304  # within the refresh
    clock.now = T0 + timedelta(seconds=2)
    due = await client.get("/display/door.qoi", headers={"If-None-Match": etag})
    assert due.status == 200  # in full, not averaged in


async def test_color_lcd_answers_keys_and_touches_without_rendering_ahead(
    aiohttp_client: ClientFactory, lcd_panel: Runtime
) -> None:
    client = await aiohttp_client(create_app(lcd_panel, clock=Clock(T0)))
    images = client.app["hub"].images
    etag = (await client.get("/display/door.png")).headers["ETag"]
    assert await images.ready("door") == [] and not images._jobs.get("door")

    await client.post("/display/door/key/4")  # NEXT, within the same second
    assert lcd_panel.selected["door"] == "status"
    opened = await client.get("/display/door.png", headers={"If-None-Match": etag})
    assert opened.status == 200
    etag = opened.headers["ETag"]
    assert not images._jobs.get("door")

    zone = next(z for z in images.touch("door").zones if "grid_lost" in z.alerts)
    at = f"{round(zone.box.cx * 0.8)}/{round(zone.box.cy * 0.8)}"
    await client.post(f"/display/door/touch/{at}")
    assert lcd_panel.board["grid_lost"].phase is Phase.ACTIVE_ACKED
    acked = await client.get("/display/door.png", headers={"If-None-Match": etag})
    assert acked.status == 200


class Poll:
    """A mono panel showing the islanded house, polled for a new image."""

    def __init__(self, client: TestClient[Any, Any], runtime: Runtime, clock: Clock) -> None:
        self.client, self.runtime, self.clock = client, runtime, clock
        self.etag = ""

    async def after(self, seconds: float, **changes: str) -> bool:
        """Whether a poll ``seconds`` after T0 gets a new image; ``changes`` (entity
        ids with ``__`` for the dot) reach the server just before it."""
        self.clock.now = T0 + timedelta(seconds=seconds)
        state = dict(self.runtime.state)
        for name, value in changes.items():
            entity_id = name.replace("__", ".")
            old = state.get(entity_id, EntityState(""))
            state[entity_id] = replace(old, state=value)
        self.runtime.update(state, self.clock.now)
        response = await self.client.get("/display/panel.png", headers={"If-None-Match": self.etag})
        self.etag = response.headers["ETag"]
        return response.status == 200


@pytest.fixture
async def poll(aiohttp_client: ClientFactory, tmp_path: Path) -> Poll:
    config_dir = Path(shutil.copytree(CONFIG, tmp_path / "config"))
    (config_dir / "displays.yaml").write_text(
        "displays:\n  panel: {theme: eink_mono, size: [800, 480], panel: mono, average: 0,"
        " pages: [security, electrical]}\n"
    )
    runtime = Runtime(load_config(config_dir))
    items = json.loads((FIXTURES / "electrical_islanded.json").read_text())
    runtime.update(snapshot_from_ha_states(items), T0)
    clock = Clock(T0)
    client = await aiohttp_client(create_app(runtime, clock=clock))
    return Poll(client, runtime, clock)


async def test_a_door_redraws_a_panel_at_every_poll_that_finds_it_changed(poll: Poll) -> None:
    assert await poll.after(0, binary_sensor__back_door="off")
    board = poll.runtime.board
    for step in range(1, 6):  # no limit, however often it flaps
        door = "on" if step % 2 else "off"
        assert await poll.after(30 * step, binary_sensor__back_door=door)
    assert not await poll.after(180)
    assert poll.runtime.board == board  # no alert redrew it


async def test_a_line_redraws_a_panel_at_most_once_a_minute(poll: Poll) -> None:
    poll.runtime.select("panel", "electrical")
    assert await poll.after(0)
    board = poll.runtime.board
    assert not await poll.after(30, sensor__battery_power="1500")  # reversed: too soon
    assert await poll.after(60)
    assert not await poll.after(120, sensor__battery_power="1600")  # only a reading
    assert await poll.after(150, sensor__battery_power="-1500")  # long since the image
    assert not await poll.after(180, sensor__battery_power="1500")
    assert not await poll.after(209, sensor__battery_power="-1500")  # back as drawn
    assert not await poll.after(240)
    assert poll.runtime.board == board


async def test_a_page_rendered_ahead_with_an_old_door_is_rendered_anew(poll: Poll) -> None:
    poll.runtime.select("panel", "electrical")
    assert await poll.after(0, binary_sensor__back_door="off")
    images = poll.client.app["hub"].images
    assert "security" in await images.ready("panel")
    stale = images._ahead["panel"]["security"].image
    assert not await poll.after(30, binary_sensor__back_door="on")  # not on this page
    await poll.client.post("/display/panel/key/4")  # NEXT
    assert poll.runtime.selected["panel"] == "security"
    assert await poll.after(31)
    assert images._image["panel"][1].etag != stale.etag
    assert images._rendered["panel"].at == poll.clock.now
