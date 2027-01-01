"""The display server: an HTML shell per display and a WebSocket of live frames,
plus PNG and QOI snapshots, key presses and touches for displays with a panel.

The config is reloaded when its files change (``watch_config``); browsers then
reload their page. A config that doesn't load at startup doesn't stop the
server: each display shows its problems (a stand-in config, see
:func:`mfdhome.config.stand_in_config`) until it loads. Browsers only ever
receive rendered SVG: the HA token stays in this process.
An optional shared display token (``MFD_DISPLAY_TOKEN``) gates every route.
Run it on the local network only.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections import defaultdict
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from html import escape
from importlib.resources import files
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import WSMsgType, web

from mfdhome.config import Config, ConfigError, Issue, load_config, stand_in_config
from mfdhome.config.inventory import statistics
from mfdhome.mfd.keys import KEY_SLOTS, Action
from mfdhome.model.recording import Recording
from mfdhome.model.state import StateSnapshot
from mfdhome.server.charts import ChartLoader, FetchHistory
from mfdhome.server.history import HistoryStore
from mfdhome.server.images import Format, PanelImages
from mfdhome.server.runtime import HISTORY_DAYS, Runtime
from mfdhome.server.store import BoardStore
from mfdhome.sources.ha import HomeAssistant
from mfdhome.sources.recorder import StateRecorder
from mfdhome.sources.scenario import ScenarioSource, StateSource, Step

logger = logging.getLogger(__name__)

type Clock = Callable[[], datetime]

#: How long an image request waits for a chart to load: less than a device's own timeout.
CHART_WAIT = 10.0

CLIENT_JS = files("mfdhome.server").joinpath("static/client.js").read_text(encoding="utf-8")

SHELL = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
html, body {{ margin: 0; height: 100%; background: {background}; overflow: hidden; }}
#screen, #screen svg {{ width: 100vw; height: 100vh; height: 100dvh; display: block; }}
body.offline::after {{ content: "OFFLINE"; position: fixed; top: 8px; right: 12px;
  font: 14px monospace; color: #928374; }}
</style></head>
<body data-display="{display}"><div id="screen">{svg}</div>
<script src="/static/client.js"></script></body></html>
"""


DEMO = """<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>mfdhome demo</title>
<style>
body {{ margin: 0; background: #1d2021; color: #ebdbb2; font: 15px monospace;
  display: flex; gap: 12px; padding: 12px; box-sizing: border-box; }}
nav {{ display: flex; flex-direction: column; gap: 8px; min-width: 12em; }}
button {{ font: inherit; padding: 10px; background: #3c3836; color: #ebdbb2;
  border: 1px solid #665c54; cursor: pointer; text-align: left; }}
button:active {{ background: #504945; }}
button.reset {{ margin-top: 16px; border-color: #fb4934; }}
main {{ display: flex; flex-wrap: wrap; gap: 12px; align-content: flex-start; flex: 1; }}
figure {{ margin: 0; }}
figcaption {{ color: #928374; }}
iframe {{ border: 1px solid #504945; width: 46vw; display: block; }}
</style></head>
<body><nav>{buttons}
<button class="reset" onclick="post('reset')">RESET</button></nav>
<main>{displays}</main>
<script>
function post(path) {{ fetch('/demo/' + path + '{query}', {{method: 'POST'}}); }}
</script></body></html>
"""


def _now() -> datetime:
    return datetime.now(UTC)


class Hub:
    """Connected displays: re-renders and pushes frames when something changes."""

    def __init__(
        self, runtime: Runtime, clock: Clock = _now, history: FetchHistory | None = None
    ) -> None:
        self.runtime = runtime
        self.clock = clock
        self.sockets: defaultdict[str, set[web.WebSocketResponse]] = defaultdict(set)
        self.last: dict[str, str] = {}
        self.images = PanelImages(runtime)
        self.charts = ChartLoader(runtime, history, self._chart_ready)

    def frame(self, display_id: str) -> dict[str, Any]:
        """The message a display should show now: its SVG (tiles name the alerts a tap
        acknowledges in ``data-ack``)."""
        return {"type": "frame", "svg": self.runtime.render(display_id)}

    async def _chart_ready(self, display_id: str) -> None:
        await self.push([display_id])

    def update_charts(self) -> None:
        """Load what the open charts need now, except on a browser display that nobody
        has open: a chart stays open until BACK, and a busy one is slow to load."""
        displays = self.runtime.config.displays.values()
        unseen = {d.id for d in displays if d.panel is None and not self.sockets.get(d.id)}
        self.charts.update(self.clock(), unseen)

    async def push(self, display_ids: list[str] | None = None, force: bool = False) -> None:
        """Send a fresh frame to each connected display whose SVG changed.

        E-paper displays poll instead, and are rendered when they do.
        """
        for display_id in display_ids or list(self.sockets):
            sockets = self.sockets.get(display_id)
            if not sockets:
                continue
            frame = self.frame(display_id)
            if not force and frame["svg"] == self.last.get(display_id):
                continue
            self.last[display_id] = frame["svg"]
            for ws in list(sockets):
                await ws.send_json(frame)

    async def reload(self) -> None:
        """Have every connected browser reload its page (after a config reload: its
        size, theme or the display itself may have changed)."""
        self.last.clear()
        for sockets in list(self.sockets.values()):
            for ws in list(sockets):
                await ws.send_json({"type": "reload"})

    async def handle(self, display_id: str, message: dict[str, Any]) -> None:
        """Apply a message from a display: a key, an acknowledgement, or a tap that opens
        a strip chart: one on a log row, or on an alert's tile with nothing left to
        acknowledge.

        A locked display ignores everything except its LOCK key.
        """
        now = self.clock()
        kind, key = message.get("type"), message.get("key")
        if kind == "key":
            action = self.runtime.press(display_id, key, now) if isinstance(key, str) else None
            if action is Action.ACK:
                await self.push()  # acknowledgement is house-wide
            elif action is not None:
                self.charts.update(now)
                await self.push([display_id])
            return
        if self.runtime.locked.get(display_id):
            return
        if kind == "chart":
            alert, at = message.get("alert"), _time(message.get("at"))
            if isinstance(alert, str) and at is not None:
                await self._open_chart(display_id, [alert], now, at)
            return
        if kind != "ack":
            return
        alerts = message.get("alerts")
        if message.get("target") == "banner":
            changed = self.runtime.acknowledge_banner(display_id, now)
        elif isinstance(alerts, list) and all(isinstance(a, str) for a in alerts):
            changed = self.runtime.acknowledge(display_id, now, ids=alerts)
            if not changed and message.get("chart"):
                await self._open_chart(display_id, alerts, now)
        else:
            return
        if changed:
            logger.info("display %s acknowledged %s", display_id, message)
            await self.push()  # acknowledgement is house-wide

    async def _open_chart(
        self, display_id: str, alerts: list[str], now: datetime, at: datetime | None = None
    ) -> None:
        if self.runtime.open_chart(display_id, alerts, at):
            self.charts.update(now)
            await self.push([display_id])


def _time(value: object) -> datetime | None:
    """An ISO 8601 time with its zone, or ``None`` if ``value`` isn't one."""
    try:
        at = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return at if at is not None and at.tzinfo is not None else None


async def _favicon(_request: web.Request) -> web.Response:
    return web.Response(status=204)


def create_app(
    runtime: Runtime,
    display_token: str | None = None,
    clock: Clock = _now,
    scenario: ScenarioSource | None = None,
    history: FetchHistory | None = None,
) -> web.Application:
    """The web app for ``runtime``. ``app["hub"]`` is the :class:`Hub`. With a
    ``scenario``, ``/demo`` shows its actions as buttons beside every display. Strip
    charts get their data from ``history``."""
    hub = Hub(runtime, clock, history)

    def authorized(request: web.Request) -> None:
        given = request.query.get("token", "")
        if display_token and not hmac.compare_digest(given, display_token):
            raise web.HTTPUnauthorized(text="display token required")

    def display_of(request: web.Request) -> str:
        authorized(request)
        display_id = request.match_info["display"]
        if display_id not in runtime.config.displays:
            raise web.HTTPNotFound(text=f"no display {display_id!r}")
        return display_id

    async def index(request: web.Request) -> web.Response:
        authorized(request)
        query = f"?token={escape(request.query['token'])}" if display_token else ""
        links = "".join(
            f'<li><a href="/display/{escape(d)}{query}">{escape(d)}</a></li>'
            for d in runtime.config.displays
        )
        problem = runtime.config.problem
        shown = f"<h1>Config error</h1><pre>{escape(str(problem))}</pre>" if problem else ""
        return web.Response(
            text=f"<!doctype html>{shown}<ul>{links}</ul>", content_type="text/html"
        )

    async def page(request: web.Request) -> web.Response:
        display_id = display_of(request)
        html = SHELL.format(
            title=escape(display_id),
            display=escape(display_id),
            background=runtime.config.theme(display_id).background,
            svg=runtime.render(display_id),
        )
        return web.Response(text=html, content_type="text/html")

    async def socket(request: web.Request) -> web.WebSocketResponse:
        display_id = display_of(request)
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        hub.sockets[display_id].add(ws)
        try:
            await ws.send_json(hub.frame(display_id))
            async for msg in ws:
                if msg.type is not WSMsgType.TEXT:
                    break
                try:
                    message = msg.json()
                except ValueError:
                    continue
                if isinstance(message, dict):
                    await hub.handle(display_id, message)
        finally:
            hub.sockets[display_id].discard(ws)
        return ws

    async def image(request: web.Request) -> web.Response:
        display_id = display_of(request)
        if runtime.config.displays[display_id].panel is None:
            raise web.HTTPNotFound(text=f"display {display_id!r} has no panel")
        format: Format = "qoi" if request.match_info["format"] == "qoi" else "png"
        # A panel redraws slowly, so it gets a chart rather than LOADING if it can.
        hub.update_charts()
        await hub.charts.wait(display_id, CHART_WAIT)
        current = await hub.images.image(display_id, hub.clock(), format)
        headers = {"ETag": f'"{current.etag}"', "Cache-Control": "no-cache"}
        if request.headers.get("If-None-Match") == f'"{current.etag}"':
            return web.Response(status=304, headers=headers)
        body = await asyncio.to_thread(current.encode, format)
        return web.Response(body=body, content_type=f"image/{format}", headers=headers)

    async def key(request: web.Request) -> web.Response:
        display_id = display_of(request)
        name = request.match_info["key"]
        if name not in KEY_SLOTS:
            raise web.HTTPNotFound(text=f"no key {name!r}; expected: {', '.join(KEY_SLOTS)}")
        await hub.handle(display_id, {"type": "key", "key": name})
        return web.Response(status=204)

    async def touch(request: web.Request) -> web.Response:
        """A touch on a panel at display pixel (x, y): acknowledges what it lands on in
        the image last served (a tile's alerts, the banner's) or presses the soft key
        there, like a tap in a browser. Anywhere else it does nothing. It can open a
        strip chart too (see :meth:`Hub.handle`)."""
        display_id = display_of(request)
        if runtime.config.displays[display_id].panel is None:
            raise web.HTTPNotFound(text=f"display {display_id!r} has no panel")
        touched = hub.images.touch(display_id)
        x, y = int(request.match_info["x"]), int(request.match_info["y"])
        zone = touched.at(x, y) if touched is not None else None
        if zone is not None and zone.key is not None:
            await hub.handle(display_id, {"type": "key", "key": zone.key})
        elif zone is not None and zone.banner:
            await hub.handle(display_id, {"type": "ack", "target": "banner"})
        elif zone is not None and zone.event is not None:
            alert, at = zone.event
            await hub.handle(display_id, {"type": "chart", "alert": alert, "at": at.isoformat()})
        elif zone is not None:
            message = {"type": "ack", "alerts": list(zone.alerts), "chart": zone.chart}
            await hub.handle(display_id, message)
        return web.Response(status=204)

    def scenario_of(request: web.Request) -> ScenarioSource:
        authorized(request)
        if scenario is None:
            raise web.HTTPNotFound(text="no scenario: serve --scenario or --demo")
        return scenario

    async def demo(request: web.Request) -> web.Response:
        source = scenario_of(request)
        token = request.query.get("token", "")
        query = f"?token={escape(token)}" if display_token else ""
        buttons = "".join(
            f"<button onclick=\"post('action/{escape(name)}')\">{escape(b.label)}</button>"
            for name, b in source.scenario.actions.items()
        )
        displays = "".join(
            f'<figure><figcaption>{escape(d.id)}</figcaption><iframe src="/display/'
            f'{escape(d.id)}{query}" style="aspect-ratio: {d.width} / {d.height}"></iframe>'
            "</figure>"
            for d in runtime.config.displays.values()
        )
        html = DEMO.format(buttons=buttons, displays=displays, query=query)
        return web.Response(text=html, content_type="text/html")

    async def demo_action(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        if not scenario_of(request).press(name):
            raise web.HTTPNotFound(text=f"no action {name!r}")
        return web.Response(status=204)

    async def demo_reset(request: web.Request) -> web.Response:
        scenario_of(request).reset()
        runtime.reset()
        await hub.push(force=True)
        return web.Response(status=204)

    async def client_js(_request: web.Request) -> web.Response:
        return web.Response(text=CLIENT_JS, content_type="application/javascript")

    async def close(_app: web.Application) -> None:
        await hub.charts.close()
        await hub.images.close()

    app = web.Application()
    app["hub"] = hub
    app.on_cleanup.append(close)
    app.router.add_get("/", index)
    app.router.add_get("/display/{display}.{format:png|qoi}", image)
    app.router.add_post("/display/{display}/key/{key}", key)
    app.router.add_post(r"/display/{display}/touch/{x:\d+}/{y:\d+}", touch)
    app.router.add_get("/display/{display}", page)
    app.router.add_get("/display/{display}/ws", socket)
    app.router.add_get("/demo", demo)
    app.router.add_post("/demo/action/{name}", demo_action)
    app.router.add_post("/demo/reset", demo_reset)
    app.router.add_get("/static/client.js", client_js)
    app.router.add_get("/favicon.ico", _favicon)
    return app


async def refresh_loop(
    hub: Hub,
    snapshot: Callable[[], StateSnapshot],
    changed: asyncio.Event,
    tick: float = 30.0,
    settle: float = 0.2,
    connected: Callable[[], bool] = lambda: True,
    speed: float = 1.0,
    recorder: StateRecorder | None = None,
) -> None:
    """Feed the runtime and push frames after HA changes, every ``tick`` seconds, and
    when a held condition is due to change.

    Changes are coalesced over ``settle`` seconds. The periodic tick catches
    entities going stale, which produces no event. ``connected`` reports
    whether Home Assistant is reachable (alerts are frozen while it isn't).
    ``speed`` is the clock's pace (a scenario's), for the wait until a held change.
    ``recorder`` keeps the states for strip charts, when they don't come from Home
    Assistant.
    """
    while True:
        wait = tick
        if (due := hub.runtime.next_change()) is not None:
            wait = min(tick, max(0.0, (due - hub.clock()).total_seconds() / speed))
        try:
            await asyncio.wait_for(changed.wait(), wait)
            await asyncio.sleep(settle)
        except TimeoutError:
            pass
        changed.clear()
        now = hub.clock()
        if recorder is not None:
            recorder.observe(snapshot(), now)
        hub.runtime.update(snapshot(), now, connected())
        hub.update_charts()
        await hub.push()


def fingerprint(config_dir: Path) -> frozenset[tuple[str, int, int]]:
    """The config's files (outside hidden folders such as ``.git``) by path,
    modification time and size."""
    return frozenset(
        (str(path.relative_to(config_dir)), stat.st_mtime_ns, stat.st_size)
        for path in config_dir.rglob("*")
        if not any(part.startswith(".") for part in path.relative_to(config_dir).parts)
        and path.is_file()
        and (stat := path.stat())
    )


def initial_config(config_dir: str | Path) -> Config:
    """The config to start serving: ``config_dir`` if it loads, otherwise a stand-in
    showing its problems (logged), so the server comes up anyway."""
    try:
        return load_config(config_dir)
    except ConfigError as exc:
        error = exc
        logger.error("the config did not load; showing its problems until it does:\n%s", exc)
    except Exception as exc:
        error = _unexpected(config_dir, exc)
        logger.exception("the config did not load; showing the error until it does")
    return stand_in_config(config_dir, error)


def _unexpected(config_dir: str | Path, exc: Exception) -> ConfigError:
    """An unexpected failure while loading, as a config error to show."""
    return ConfigError([Issue(Path(config_dir), None, "", f"could not load: {exc!r}")])


async def watch_config(
    hub: Hub,
    config_dir: Path,
    changed: asyncio.Event,
    every: float = 30.0,
    pull: Callable[[], None] | None = None,
    pull_every: float = 0.0,
) -> None:
    """Reload the config once its files have changed and then held still for one
    check (every ``every`` seconds), so a half-saved edit isn't loaded. ``pull``
    (the add-on's git update) runs first, every ``pull_every`` seconds.

    A config that doesn't load is logged and the server keeps the one it has,
    until the files change again; while it serves a stand-in (no config has
    loaded yet), the stand-in is replaced by one showing the new problems.
    Nothing here stops the server.
    """
    loaded = await asyncio.to_thread(fingerprint, config_dir)
    candidate: frozenset[tuple[str, int, int]] | None = None
    pulled = time.monotonic()
    while True:
        await asyncio.sleep(every)
        try:
            if pull is not None and pull_every > 0 and time.monotonic() - pulled >= pull_every:
                pulled = time.monotonic()
                await asyncio.to_thread(pull)
            seen = await asyncio.to_thread(fingerprint, config_dir)
            if seen == loaded or seen != candidate:
                candidate = None if seen == loaded else seen
                continue
            loaded, candidate = seen, None
            config = await asyncio.to_thread(load_config, config_dir)
        except Exception as exc:
            if hub.runtime.config.problem is None:
                if isinstance(exc, ConfigError):
                    logger.error("config not reloaded; still serving the previous one:\n%s", exc)
                else:
                    logger.exception("config watch failed; still serving the previous config")
                continue
            error = exc if isinstance(exc, ConfigError) else _unexpected(config_dir, exc)
            logger.error("the config still does not load:\n%s", error)
            config = stand_in_config(config_dir, error)
        hub.runtime.reload(config)
        if config.problem is None:
            logger.info("config reloaded from %s", config_dir)
        await hub.reload()
        changed.set()  # the new stale policy, averaging and alerts apply at once


async def serve(
    config_dir: str,
    ha_url: str | None = None,
    ha_token: str | None = None,
    *,
    source: StateSource | None = None,
    host: str = "0.0.0.0",
    port: int = 8099,
    board_path: str | None = "var/board.json",
    history_path: str | None = "var/history.jsonl",
    history_days: int = HISTORY_DAYS,
    display_token: str | None = None,
    pull: Callable[[], None] | None = None,
    pull_every: float = 0.0,
    events: bool = False,
) -> None:
    """Run everything: state source, runtime, refresh loop, config watch and web
    server.

    States come from ``source`` if given (a states file or scenario, for
    developing without Home Assistant), otherwise from Home Assistant. With
    ``events``, Home Assistant also receives each alert's change as an
    ``mfdhome_alert`` event (the add-on's: a second server would notify twice).
    A scenario brings its own clock (``speed``, ``advance``), acknowledgements,
    captions and the ``/demo`` page. The board and history are kept in memory
    where their path is ``None``. ``pull`` updates the config's repository,
    every ``pull_every`` seconds.

    Only a port in use (or no state source) stops it: a config that doesn't load
    is shown on the displays until it does (:func:`initial_config`).
    """
    runtime = Runtime(
        initial_config(config_dir),
        BoardStore(board_path) if board_path else None,
        HistoryStore(history_path) if history_path else None,
        timedelta(days=history_days),
    )
    scenario = source if isinstance(source, ScenarioSource) else None
    clock = scenario.clock if scenario else _now
    speed = scenario.speed if scenario else 1.0  # the tick and settling run at its pace
    recorder = StateRecorder()

    async def fetch(
        needs: Mapping[str, frozenset[str]], start: datetime, end: datetime
    ) -> Recording:
        if isinstance(source, HomeAssistant):
            return await source.history(needs, start, end)
        return await recorder.history(needs, start, end)

    app = create_app(runtime, display_token, clock, scenario, fetch)
    runner = web.AppRunner(app)
    await runner.setup()
    changed = asyncio.Event()

    async def on_change(_ids: frozenset[str] | None) -> None:
        if scenario is not None:
            runtime.caption = scenario.caption
        changed.set()

    if scenario is not None:

        def on_step(step: Step) -> None:  # acknowledge once the step's states apply
            if step.ack is not None:
                now = clock()
                runtime.update(scenario.snapshot, now, scenario.connected)
                runtime.acknowledge_step(step.ack, step.by, now)

        scenario.on_step = on_step

    async with aiohttp.ClientSession() as session:
        if source is None:
            if not ha_url or not ha_token:
                raise ValueError("serve needs a state source, or HA_URL and HA_TOKEN")
            source = HomeAssistant(
                ha_url, ha_token, session, statistics=lambda: statistics(runtime.config)
            )
            if events:
                runtime.publish = source.fire_event  # alert changes as HA events
        states = source
        await web.TCPSite(runner, host, port).start()
        logger.info("serving %d displays on http://%s:%d", len(runtime.config.displays), host, port)
        try:
            await asyncio.gather(
                states.run(on_change),
                refresh_loop(
                    app["hub"],
                    lambda: states.snapshot,
                    changed,
                    tick=30.0 / speed,
                    settle=0.2 / speed,
                    connected=lambda: states.connected,
                    speed=speed,
                    recorder=None if isinstance(states, HomeAssistant) else recorder,
                ),
                watch_config(
                    app["hub"], Path(config_dir), changed, pull=pull, pull_every=pull_every
                ),
            )
        finally:
            await runner.cleanup()
