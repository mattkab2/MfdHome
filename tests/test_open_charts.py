"""Strip charts on displays: opening, keys, loading, closing."""

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestClient, TestServer

from mfdhome.config import Config, load_config
from mfdhome.mfd.alerts import Phase
from mfdhome.mfd.history import AlertEvent, EventKind
from mfdhome.mfd.keys import Action
from mfdhome.model.alert import Severity
from mfdhome.model.recording import Recording, thinned
from mfdhome.model.state import EntityState, StateSnapshot
from mfdhome.server.app import create_app
from mfdhome.server.charts import LEAD
from mfdhome.server.runtime import SPANS, ChartData, Runtime
from mfdhome.sources.ha import HistoryError, HomeAssistant
from mfdhome.sources.recorder import KEEP, StateRecorder
from tests.fake_ha import TOKEN, FakeHA
from tests.support import FIXTURES

type ClientFactory = Callable[[web.Application], Awaitable[TestClient[Any, Any]]]
type ServerFactory = Callable[[Any], Awaitable[TestServer]]
T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)


@cache
def config() -> Config:
    return load_config(FIXTURES / "chart")


def states(**values: str) -> StateSnapshot:
    """``sensor__x="1"`` as ``sensor.x``; whatever else the alerts read is quiet."""
    quiet = {
        "sensor__freezer": "0",
        "switch__freezer": "on",
        "sensor__load": "5",
        "sensor__rate": "50",
        "binary_sensor__door": "off",
        "sensor__radio": "ready",
        **{f"binary_sensor__leak_{i}": "off" for i in "abc"},
    }
    return {k.replace("__", ".", 1): EntityState(v) for k, v in {**quiet, **values}.items()}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class History:
    """Answers with a flat freezer, or as told to."""

    def __init__(self) -> None:
        self.calls: list[tuple[datetime, datetime]] = []
        self.error: Exception | None = None
        self.gate = asyncio.Event()
        self.gate.set()

    async def __call__(
        self, needs: Mapping[str, frozenset[str]], start: datetime, end: datetime
    ) -> Recording:
        self.calls.append((start, end))
        await self.gate.wait()
        if self.error:
            raise self.error
        return Recording(start, end, {e: ((start, EntityState("3")),) for e in needs})


def freezing(clock: Clock) -> Runtime:
    """A runtime with the freezer alert raised at T0 (after its hold)."""
    runtime = Runtime(config(), tz=UTC)
    for minute in (-10, 0):
        runtime.update(states(sensor__freezer="20"), T0 + timedelta(minutes=minute))
    assert runtime.board["freezer"].phase is Phase.ACTIVE_UNACKED
    return runtime


def loaded(runtime: Runtime, display: str, now: datetime) -> None:
    """Give the display's chart data without a loader."""
    chart = runtime.charts[display]
    start, end = runtime.chart_window(chart, now)
    ids = ("sensor.freezer", "switch.freezer", "climate.main", "sensor.airflow")
    recording = Recording(start, end, {i: ((start, EntityState("3")),) for i in ids})
    events = len(runtime.events_of(chart.alert_id))
    runtime.chart_loaded(display, chart.wants, ChartData(recording, (), start, end, now, events))


class TestRuntime:
    def test_keys(self) -> None:
        runtime = freezing(Clock())
        assert runtime.open_chart("tablet", ["freezer"])
        assert ">LOADING<" in runtime.render("tablet")
        loaded(runtime, "tablet", T0)
        drawing = runtime.render("tablet")
        assert 'data-chart="freezer"' in drawing and ">SPAN 6H<" in drawing
        assert 'id="banner"' in drawing  # still there, and still acknowledges
        assert runtime.press("tablet", "4", T0) is Action.SPAN
        assert runtime.charts["tablet"].span == timedelta(hours=24)
        drawing = runtime.render("tablet")
        assert ">LOADING<" in drawing and ">SPAN 24H<" in drawing  # other data
        runtime.press("tablet", "4", T0)
        assert runtime.charts["tablet"].span == SPANS[0]
        assert runtime.press("tablet", "3", T0) is None  # one page
        assert runtime.press("tablet", "1", T0) is Action.BACK
        assert 'data-page="home"' in runtime.render("tablet")

    def test_paging(self) -> None:
        # So low that each of the freezer's two strips needs a page.
        runtime = freezing(Clock())
        runtime._canvas = lambda display_id: (1000.0, 230.0)  # type: ignore[method-assign]
        runtime.open_chart("tablet", ["freezer"])
        loaded(runtime, "tablet", T0)
        assert "PAGE 1/2" in runtime.render("tablet")
        assert runtime.press("tablet", "3", T0) is Action.PAGE_DOWN
        assert "PAGE 2/2" in runtime.render("tablet")
        assert runtime.press("tablet", "3", T0) is None
        assert runtime.press("tablet", "2", T0) is Action.PAGE_UP
        assert "PAGE 1/2" in runtime.render("tablet")

    def test_a_display_without_keys_has_them_on_a_chart(self) -> None:
        runtime = freezing(Clock())
        assert "key-1" not in runtime.render("kiosk")
        assert runtime.press("kiosk", "1", T0) is None
        runtime.open_chart("kiosk", ["freezer"])
        assert "BACK" in runtime.render("kiosk")
        runtime.press("kiosk", "1", T0)
        assert 'data-page="alerts"' in runtime.render("kiosk")

    def test_which_alert_of_a_tile(self) -> None:
        runtime = Runtime(config(), tz=UTC)
        runtime.open_chart("tablet", ["door", "rate"])
        assert runtime.charts["tablet"].alert_id == "door"  # none ever raised: the first
        runtime.record([AlertEvent(T0, EventKind.RAISED, i) for i in ("door", "rate")])
        runtime.open_chart("tablet", ["door", "rate"])
        assert runtime.charts["tablet"].alert_id == "rate"  # raised last
        runtime = freezing(Clock())
        runtime.open_chart("tablet", ["door", "rate", "freezer"])
        assert runtime.charts["tablet"].alert_id == "freezer"  # lit
        assert not runtime.open_chart("tablet", ["gone"])

    def test_order_on_a_shared_tile(self) -> None:
        leaks = ["leak.a", "leak.b", "leak.c"]
        runtime = Runtime(config(), tz=UTC)
        runtime.update(states(), T0)
        runtime.record([AlertEvent(T0, EventKind.RAISED, i) for i in ("leak.b", "leak.c")])
        runtime.open_chart("tablet", leaks)
        assert runtime.charts["tablet"].alerts == ("leak.c", "leak.b", "leak.a")  # raised last
        runtime.update(states(binary_sensor__leak_a="on"), T0 + HOUR)
        runtime.open_chart("tablet", leaks)
        assert runtime.charts["tablet"].alerts == ("leak.a", "leak.c", "leak.b")  # lit first
        # The tile of one instance opens it, then the others.
        runtime.open_chart("tablet", ["leak.b"])
        assert runtime.charts["tablet"].alerts == ("leak.b", "leak.a", "leak.c")
        runtime.open_chart("tablet", ["leak.b"], T0)  # a log row: only its alert
        assert runtime.charts["tablet"].alerts == ("leak.b",)

    def test_paging_through_alerts(self) -> None:
        runtime = freezing(Clock())
        runtime._canvas = lambda display_id: (1000.0, 230.0)  # type: ignore[method-assign]
        runtime.open_chart("tablet", ["freezer", "door"])

        def title() -> str:
            found = re.search(r"ALERT \d/\d( · PAGE \d/\d)?", runtime.render("tablet"))
            return found[0] if found else ""

        assert title() == "ALERT 1/2"  # also while loading
        loaded(runtime, "tablet", T0)
        seen = [title()]
        runtime.press("tablet", "4", T0)
        for key in "3332222":
            loaded(runtime, "tablet", T0)
            assert runtime.press("tablet", key, T0) is not None
            loaded(runtime, "tablet", T0)
            seen.append(title())
        first, last, door = "ALERT 1/2 · PAGE 1/2", "ALERT 1/2 · PAGE 2/2", "ALERT 2/2"
        assert seen == [first, last, door, first, door, last, first, door]
        assert runtime.charts["tablet"].span == SPANS[2]  # kept from chart to chart

    def test_windows(self) -> None:
        runtime = freezing(Clock())
        now = T0 + 12 * HOUR
        runtime.open_chart("tablet", ["freezer"])
        assert runtime.chart_window(runtime.charts["tablet"], now) == (now - 6 * HOUR, now)
        runtime.open_chart("tablet", ["freezer"], T0)  # from the log
        assert runtime.chart_window(runtime.charts["tablet"], now) == (T0 - 3 * HOUR, T0 + 3 * HOUR)
        assert runtime.chart_window(runtime.charts["tablet"], T0 + HOUR)[1] == T0 + HOUR

    def test_severity_before_the_history(self) -> None:
        runtime = freezing(Clock())
        assert runtime._severity_before("freezer") is None  # its raise is known
        runtime.history.clear()
        assert runtime._severity_before("freezer") is Severity.CAUTION
        assert runtime._severity_before("door") is None
        runtime.record([AlertEvent(T0, EventKind.CLEARED, "door")])
        assert runtime._severity_before("door") is Severity.ADVISORY

    def test_late_data_for_another_span_is_dropped(self) -> None:
        runtime = freezing(Clock())
        runtime.open_chart("tablet", ["freezer"])
        wants = runtime.charts["tablet"].wants
        runtime.press("tablet", "4", T0)
        runtime.chart_loaded("tablet", wants, None)
        assert not runtime.charts["tablet"].failed

    def test_reload_closes_charts(self) -> None:
        runtime = freezing(Clock())
        runtime.open_chart("tablet", ["freezer"])
        runtime.reload(config())
        assert not runtime.charts


async def frame_with(ws: Any, text: str) -> str:
    """The next frame holding ``text``."""
    while True:
        frame: str = (await asyncio.wait_for(ws.receive_json(), 5))["svg"]
        if text in frame:
            return frame


class TestBrowser:
    async def test_paging_loads_the_next_alert(
        self, aiohttp_client: ClientFactory, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("INFO")
        runtime = Runtime(config(), tz=UTC)
        runtime.update(states(), T0)
        client = await aiohttp_client(create_app(runtime, clock=Clock(), history=History()))
        ws = await client.ws_connect("/display/kiosk/ws")
        frame = (await ws.receive_json())["svg"]
        tile = re.search(r'data-ack="(leak[^"]*)" data-chart=""', frame)
        assert tile is not None
        await ws.send_json({"type": "ack", "alerts": tile[1].split(), "chart": True})
        assert "LEAK: ATTIC" in await frame_with(ws, "BINARY_SENSOR.LEAK_A")
        await ws.send_json({"type": "key", "key": "3"})
        frame = await frame_with(ws, "BINARY_SENSOR.LEAK_B")
        assert "LEAK: BATH" in frame and "ALERT 2/3" in frame
        assert re.search(r"leak\.b: 1 changes fetched in .*, read in .*, drawn in", caplog.text)
        await ws.close()

    async def test_first_tap_acknowledges_second_opens(self, aiohttp_client: ClientFactory) -> None:
        clock, history = Clock(), History()
        runtime = freezing(clock)
        now = clock.now = T0 + 2 * HOUR
        client = await aiohttp_client(create_app(runtime, clock=clock, history=history))
        ws = await client.ws_connect("/display/kiosk/ws")
        first = (await ws.receive_json())["svg"]
        assert 'data-ack="freezer" data-chart=""' in first  # the alert's tile
        system = re.search(r'data-ack="freezer [^"]*"(.)', first)
        assert system and system[1] == ">"  # the system's tile opens nothing
        tap = {"type": "ack", "alerts": ["freezer"], "chart": True}
        history.gate.clear()
        await ws.send_json(tap)
        assert 'data-page="alerts"' in (await ws.receive_json())["svg"]
        assert runtime.board["freezer"].phase is Phase.ACTIVE_ACKED and not runtime.charts
        await ws.send_json({**tap, "chart": False})  # a system tile
        await ws.send_json(tap)
        assert ">LOADING<" in (await ws.receive_json())["svg"]
        history.gate.set()
        drawing = await frame_with(ws, "SENSOR.FREEZER")
        assert "RAISED 12:00 CAUTION" in drawing
        lead = timedelta(minutes=10) + LEAD  # its hold, and some more
        assert history.calls == [(now - 6 * HOUR - lead, now)]
        await ws.send_json({"type": "key", "key": "1"})
        await frame_with(ws, 'data-page="alerts"')
        await ws.close()

    async def test_log_rows(self, aiohttp_client: ClientFactory) -> None:
        clock = Clock()
        runtime = freezing(clock)
        runtime.select("tablet", "log")
        client = await aiohttp_client(create_app(runtime, clock=clock, history=History()))
        ws = await client.ws_connect("/display/tablet/ws")
        row = re.search(r'data-log="(\S+) (\S+)"', (await ws.receive_json())["svg"])
        assert row is not None
        for bad in ({"alert": "gone", "at": row[2]}, {"alert": "freezer", "at": "now"}, {}):
            await ws.send_json({"type": "chart", **bad})
        await ws.send_json({"type": "chart", "alert": row[1], "at": row[2]})
        await frame_with(ws, "SENSOR.FREEZER")
        assert runtime.charts["tablet"].at == T0
        assert runtime.board["freezer"].phase is Phase.ACTIVE_UNACKED  # nothing acknowledged
        await ws.close()

    async def test_a_locked_display_opens_nothing(self, aiohttp_client: ClientFactory) -> None:
        runtime = freezing(Clock())
        runtime.locked["tablet"] = True
        app = create_app(runtime, clock=Clock(), history=History())
        await aiohttp_client(app)
        at = T0.isoformat()
        await app["hub"].handle("tablet", {"type": "chart", "alert": "freezer", "at": at})
        await app["hub"].handle("tablet", {"type": "ack", "alerts": ["door"], "chart": True})
        assert not runtime.charts

    async def test_failure_is_shown_and_tried_again(self, aiohttp_client: ClientFactory) -> None:
        clock, history = Clock(), History()
        history.error = HistoryError("no")
        runtime = freezing(clock)
        app = create_app(runtime, clock=clock, history=history)
        client = await aiohttp_client(app)
        await client.ws_connect("/display/tablet/ws")  # someone is looking
        hub = app["hub"]

        async def settle() -> None:
            hub.update_charts()
            await hub.charts.wait("tablet", 5)

        runtime.open_chart("tablet", ["freezer"])
        await settle()
        assert ">HISTORY NOT AVAILABLE<" in runtime.render("tablet")
        await settle()
        assert len(history.calls) == 1  # not at once
        history.error = None
        clock.now += timedelta(seconds=35)
        await settle()
        assert "SENSOR.FREEZER" in runtime.render("tablet")
        # Later failures keep what there is.
        history.error = HistoryError("no")
        clock.now += timedelta(seconds=35)
        await settle()
        assert len(history.calls) == 3
        assert "SENSOR.FREEZER" in runtime.render("tablet")
        # An event of its alert is shown without waiting.
        history.error = None
        runtime.acknowledge("tablet", clock.now, ["freezer"])
        await settle()
        assert len(history.calls) == 4
        await settle()
        assert len(history.calls) == 4

    async def test_the_past_is_loaded_once(self, aiohttp_client: ClientFactory) -> None:
        clock, history = Clock(), History()
        runtime = freezing(clock)
        app = create_app(runtime, clock=clock, history=history)
        client = await aiohttp_client(app)
        await client.ws_connect("/display/tablet/ws")  # someone is looking
        runtime.open_chart("tablet", ["freezer"], T0 - 48 * HOUR)
        for _ in range(3):
            app["hub"].update_charts()
            await app["hub"].charts.wait("tablet", 5)
            clock.now += timedelta(minutes=1)
        assert len(history.calls) == 1

    async def test_stays_open_but_loads_only_while_seen(
        self, aiohttp_client: ClientFactory
    ) -> None:
        clock, history = Clock(), History()
        runtime = freezing(clock)
        app = create_app(runtime, clock=clock, history=history)
        client = await aiohttp_client(app)
        runtime.open_chart("tablet", ["freezer"])
        clock.now += 24 * HOUR
        app["hub"].update_charts()
        await app["hub"].charts.wait("tablet", 5)
        assert history.calls == [] and "tablet" in runtime.charts
        ws = await client.ws_connect("/display/tablet/ws")
        await ws.receive_json()
        app["hub"].update_charts()
        await frame_with(ws, "SENSOR.FREEZER")
        await ws.close()


async def test_panel_touch_opens_a_chart_and_gets_it_at_once(aiohttp_client: ClientFactory) -> None:
    clock, history = Clock(), History()
    runtime = freezing(clock)
    runtime.select("paper", "log")
    app = create_app(runtime, clock=clock, history=history)
    client = await aiohttp_client(app)
    page = await (await client.get("/display/paper.png")).read()
    zone = next(z for z in app["hub"].images.touch("paper").zones if z.event)
    x, y = int(zone.box.cx), int(zone.box.cy)
    await client.post(f"/display/paper/touch/{x}/{y}")
    first = await client.get("/display/paper.png")  # waits for the history
    assert runtime.charts["paper"].data is not None
    chart = await first.read()
    assert chart != page
    etag = {"If-None-Match": first.headers["ETag"]}
    assert (await client.get("/display/paper.png", headers=etag)).status == 304
    # Its keys are where they are drawn; BACK shows the page again.
    zones = app["hub"].images.touch("paper").zones
    assert [z.key for z in zones if z.key] == ["1", "2", "3", "4"]
    assert await app["hub"].images.ready("paper") == ["log"]  # rendered ahead
    await client.post("/display/paper/key/1")
    assert await (await client.get("/display/paper.png")).read() == page


class TestLiveHistory:
    async def test_over_the_live_connection(self, aiohttp_server: ServerFactory) -> None:
        fake = FakeHA([{"entity_id": "sensor.a", "state": "1", "attributes": {}}])
        fake.history = {"sensor.a": [{"s": "1", "lu": T0.timestamp()}]}
        server = await aiohttp_server(fake.app())
        ready = asyncio.Event()

        async def on_change(_ids: object) -> None:
            ready.set()

        async with ClientSession() as session:
            client = HomeAssistant(str(server.make_url("")), TOKEN, session)
            needs = {"sensor.a": frozenset[str]()}
            with pytest.raises(HistoryError, match="not connected"):
                await client.history(needs, T0, T0 + HOUR)
            task = asyncio.create_task(client.run(on_change))
            await asyncio.wait_for(ready.wait(), 5)
            found = await client.history(needs, T0, T0 + HOUR)
            assert found.changes["sensor.a"][0][1].state == "1"
            fake.refuse_history = True
            with pytest.raises(HistoryError, match="refused"):
                await client.history(needs, T0, T0 + HOUR)
            # Giving up on an answer that is then a refusal does no harm either.
            fake.history_gate.clear()
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(client.history(needs, T0, T0 + HOUR), 0.05)
            fake.history_gate.set()
            fake.refuse_history = False
            await client.history(needs, T0, T0 + HOUR)
            assert client.connected and fake.connections == 1
            # Losing the connection ends the wait.
            fake.history_gate.clear()
            waiting = asyncio.create_task(client.history(needs, T0, T0 + HOUR))
            await asyncio.sleep(0.05)
            fake.history_gate.set()
            await fake.drop()
            with pytest.raises(HistoryError):
                await asyncio.wait_for(waiting, 5)
                await asyncio.wait_for(client.history(needs, T0, T0 + HOUR), 5)
            task.cancel()


class TestRecorder:
    async def test_remembers_changes(self) -> None:
        recorder = StateRecorder()
        for minute, value in enumerate(["1", "1", "2", None, "3"]):
            snapshot = {} if value is None else {"sensor.a": EntityState(value)}
            recorder.observe(snapshot, T0 + timedelta(minutes=minute))
        end = T0 + timedelta(minutes=4)
        found = await recorder.history({"sensor.a": frozenset()}, T0 - HOUR, end)
        assert found.start == T0  # nothing is known before
        assert [s.state for _, s in found.changes["sensor.a"]] == ["1", "2", "unavailable", "3"]
        late = await recorder.history(
            {"sensor.a": frozenset()}, T0 + timedelta(minutes=2, seconds=30), end
        )
        assert [s.state for _, s in late.changes["sensor.a"]] == ["2", "unavailable", "3"]

    async def test_forgets_what_is_too_old(self) -> None:
        recorder = StateRecorder()
        for hour in range(100):
            recorder.observe({"sensor.a": EntityState(str(hour))}, T0 + hour * HOUR)
        assert len(recorder._changes["sensor.a"]) <= KEEP / HOUR + 2


def test_thinned_keeps_spikes_and_gaps() -> None:
    changes = [(T0 + timedelta(seconds=i), EntityState(str(i % 10))) for i in range(3600)]
    changes[1234] = (changes[1234][0], EntityState("999"))
    changes[2000] = (changes[2000][0], EntityState("unavailable"))
    full = Recording(T0, T0 + HOUR, {"a": tuple(changes), "b": tuple(changes)})
    slim = thinned(full, {"a"}, T0, T0 + HOUR, 60)
    assert slim.changes["b"] == full.changes["b"]
    kept = slim.changes["a"]
    assert len(kept) < 300
    assert changes[1234] in kept and changes[2000] in kept and changes[2001] in kept
    assert list(kept) == sorted(kept, key=lambda c: c[0])
