"""The ``mfdhome`` command line: check and edit configs, list their alerts, dump HA states,
simulate and record scenarios, render and serve displays, relay a server, and run
as a Home Assistant add-on.

Set ``MFD_DISPLAY_TOKEN`` to require ``?token=...`` on display URLs.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from difflib import get_close_matches
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from mfdhome.config import Config, ConfigError, load_config
from mfdhome.config.catalogue import catalogue
from mfdhome.config.inventory import entity_uses, history_needs, statistics
from mfdhome.config.load import load_scenario
from mfdhome.config.schema import parse_duration
from mfdhome.mfd.display import Display
from mfdhome.mfd.strips import strips
from mfdhome.model.alert import AlertDef
from mfdhome.model.state import StateSnapshot, snapshot_from_ha_states
from mfdhome.record import frames, write
from mfdhome.render.chart import Chart, chart_document, chart_window, draw_chart
from mfdhome.render.page import (
    MIN_BANNER,
    banner_room,
    canvas_height,
    hidden_arrows,
    strip_overlaps,
)
from mfdhome.render.panels import PANELS
from mfdhome.render.raster import rasterize
from mfdhome.replay import replay
from mfdhome.server.addon import read_options, serve_args, sync_config
from mfdhome.server.app import serve
from mfdhome.server.editor import create_editor
from mfdhome.server.images import stamp_text
from mfdhome.server.relay import run_relay
from mfdhome.server.runtime import HISTORY_DAYS, Runtime
from mfdhome.simulate import simulate, unknown_ids
from mfdhome.sources.fixture import load_fixture
from mfdhome.sources.ha import AuthError, HomeAssistant, ProtocolError, Wanted
from mfdhome.sources.recording import load_recording, to_json
from mfdhome.sources.scenario import (
    Scenario,
    ScenarioSource,
    StateSource,
    StaticSource,
    with_action,
)
from mfdhome.themes.builtin import THEMES
from mfdhome.themes.target import Target

logger = logging.getLogger(__name__)

#: Attributes kept by ``dump-states --scrub``: what pages read (units and classes,
#: thermostats' and water heaters' temperatures, setpoints and action, valve and
#: cover positions). Everything else, names included, may identify the house.
SCRUB_KEEP_ATTRIBUTES = frozenset(
    {
        "unit_of_measurement",
        "device_class",
        "state_class",
        "current_temperature",
        "temperature",
        "target_temp_low",
        "target_temp_high",
        "hvac_action",
        "current_humidity",
        "current_position",
    }
)
#: Domains dropped by ``--scrub``: they carry people and locations.
SCRUB_DROP_DOMAINS = frozenset({"person", "device_tracker", "zone", "camera", "image"})


def load_dotenv(path: Path = Path(".env")) -> None:
    """Read ``KEY=VALUE`` lines into the environment; existing variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


#: Home Assistant's websocket API through the Supervisor, for an add-on.
SUPERVISOR_WEBSOCKET = "ws://supervisor/core/websocket"


def ha_credentials() -> tuple[str, str]:
    """Where and how to reach Home Assistant: ``HA_URL`` and ``HA_TOKEN`` from the
    environment (or ``.env``) or, in a Home Assistant add-on with neither set,
    the Supervisor's proxy and the ``SUPERVISOR_TOKEN`` it provides."""
    load_dotenv()
    url, token = os.environ.get("HA_URL"), os.environ.get("HA_TOKEN")
    if url and token:
        return url, token
    supervisor = os.environ.get("SUPERVISOR_TOKEN")
    if supervisor and not url and not token:
        return SUPERVISOR_WEBSOCKET, supervisor
    raise SystemExit("set HA_URL and HA_TOKEN (environment or .env), or run as an add-on")


async def ask_ha[T](ask: Callable[[HomeAssistant], Awaitable[T]]) -> T:
    """What ``ask`` gets from Home Assistant. Exits with a one-line reason if it can't."""
    url, token = ha_credentials()
    try:
        async with aiohttp.ClientSession() as session:
            return await ask(HomeAssistant(url, token, session))
    except AuthError as exc:
        raise SystemExit(f"Home Assistant at {url} refused HA_TOKEN: {exc}") from None
    except (aiohttp.ClientError, OSError, ProtocolError, ValueError) as exc:
        raise SystemExit(f"cannot read Home Assistant at {url}: {exc}") from None


async def fetch_states(stats: Wanted = ()) -> list[dict[str, Any]]:
    """Every current HA state, plus ``stats`` (statistics, keyed ``entity#kind/window``),
    in the ``/api/states`` shape. Exits with a one-line reason if it can't."""
    snapshot = await ask_ha(lambda ha: ha.states_once(stats))
    return [
        {
            "entity_id": entity_id,
            "state": entity.state,
            "attributes": dict(entity.attributes),
            **({"last_reported": entity.reported.isoformat()} if entity.reported else {}),
        }
        for entity_id, entity in sorted(snapshot.items())
    ]


def scrub(states: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop people/location domains and every attribute not needed to render."""
    return [
        {
            **item,
            "attributes": {
                k: v for k, v in item.get("attributes", {}).items() if k in SCRUB_KEEP_ATTRIBUTES
            },
        }
        for item in states
        if item["entity_id"].partition(".")[0] not in SCRUB_DROP_DOMAINS
    ]


def cmd_check(args: argparse.Namespace) -> int:
    """``mfdhome check``: validate a config, optionally against HA's entities."""
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"config ok: {len(config.pages)} pages, {len(config.alerts.alerts)} alerts")
    style = config.defs.style
    for page_id, page in config.pages.items():
        for note in [*hidden_arrows(page, THEMES["lcd"]), *strip_overlaps(page, style)]:
            print(f"warning: page {page_id!r}: {note}")
    for display in config.displays.values():
        for page_id in display.pages if display.controls else ():
            room = banner_room(config.pages[page_id], True, display.panel is not None, style)
            if room < MIN_BANNER:
                print(
                    f"warning: display {display.id!r}: the banner is {room:g} wide on page"
                    f" {page_id!r} between its keys (at least {MIN_BANNER:g}): narrower keys"
                )
    uses = entity_uses(config)
    placeholders = config.defs.placeholders
    for entity_id in sorted(placeholders - uses.keys()):
        print(f"warning: placeholder {entity_id} is used nowhere")
    if args.placeholders:
        for entity_id in sorted(placeholders & uses.keys()):
            print(f"placeholder {entity_id}: used by {', '.join(uses[entity_id])}")
    snapshot: StateSnapshot | None = None
    if args.states:
        snapshot = load_fixture(args.states)
    elif args.ha:
        snapshot = snapshot_from_ha_states(asyncio.run(fetch_states(statistics(config))))
    if snapshot is None:
        return 0
    for entity_id, stat in sorted(statistics(config)):
        source = snapshot.get(entity_id)
        if source is not None and "state_class" not in source.attributes:
            print(f"no statistics for {entity_id} (no state_class): {stat.kind} over {stat.window}")
    for entity_id in sorted(placeholders & snapshot.keys()):
        print(f"warning: placeholder {entity_id} exists now: remove it from placeholders")
    missing = {e: u for e, u in uses.items() if e not in snapshot and e not in placeholders}
    for entity_id, where in missing.items():
        print(f"unknown entity {entity_id}: used by {', '.join(where)}")
    if missing:
        print(f"{len(missing)} unknown entities", file=sys.stderr)
        return 1
    waiting = len(placeholders & uses.keys() - snapshot.keys())
    print("every bound entity exists" + (f" ({waiting} placeholders to come)" if waiting else ""))
    return 0


def cmd_alerts(args: argparse.Namespace) -> int:
    """``mfdhome alerts``: the alert catalogue as a Markdown table."""
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    text = catalogue(config.alerts)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def cmd_dump_states(args: argparse.Namespace) -> int:
    """``mfdhome dump-states``: write HA's current states as JSON, with the statistics
    ``--config`` reads."""
    stats: Wanted = ()
    if args.config:
        try:
            stats = statistics(load_config(args.config))
        except ConfigError as exc:
            print(exc, file=sys.stderr)
            return 1
    states = asyncio.run(fetch_states(stats))
    if args.scrub:
        states = scrub(states)
    text = json.dumps(states, indent=1, sort_keys=True) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote {len(states)} states to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def _alert(config: Config, alert_id: str) -> AlertDef:
    """The alert ``alert_id``; exits with similar ids when there is none."""
    known = config.alerts.by_id()
    if alert_id in known:
        return known[alert_id]
    near = [i for i in known if i.startswith(f"{alert_id}.")]
    near = near or get_close_matches(alert_id, known, n=3, cutoff=0.5)
    raise SystemExit(f"no alert {alert_id!r}" + (f"; try: {', '.join(near)}" if near else ""))


def _span(text: str, option: str) -> timedelta:
    span = parse_duration(text)
    if not span:
        raise SystemExit(f"{option}: not a duration: {text!r}")
    return span


def cmd_dump_history(args: argparse.Namespace) -> int:
    """``mfdhome dump-history``: write the recent history of what alerts read, as JSON."""
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    needs: dict[str, frozenset[str]] = {}
    for alert_id in args.alert:
        for entity_id, attributes in history_needs(config, _alert(config, alert_id)).items():
            needs[entity_id] = needs.get(entity_id, frozenset()) | attributes
    end = datetime.now(UTC)
    start = end - _span(args.span, "--span")
    recording = asyncio.run(ask_ha(lambda ha: ha.history_once(needs, start, end)))
    for entity_id in (e for e, changes in recording.changes.items() if not changes):
        print(f"no history for {entity_id}", file=sys.stderr)
    Path(args.output).write_text(json.dumps(to_json(recording)) + "\n", encoding="utf-8")
    count = sum(map(len, recording.changes.values()))
    print(f"wrote {count} changes of {len(needs)} entities to {args.output}", file=sys.stderr)
    return 0


def _draw_chart(config: Config, display: Display, args: argparse.Namespace) -> str:
    """The chart of ``--chart``'s alert on ``display``, from the ``--history`` file."""
    alert = _alert(config, args.chart)
    if args.history is None:
        raise SystemExit("--chart needs --history (a file from mfdhome dump-history)")
    try:
        recording = load_recording(args.history)
        if args.now is not None:
            recording = recording.until(render_time({}, args.now))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    if recording.end <= recording.start:
        raise SystemExit("--now: before the history starts")
    if not args.verbose:
        logging.getLogger("mfdhome.server.runtime").setLevel(logging.WARNING)
    played = replay(config, alert, recording)
    start, end = chart_window(
        played.events, played.before, recording.end, _span(args.span, "--span")
    )
    chart = Chart(
        alert,
        strips(alert, config.defs.held),
        played.recording,
        start,
        end,
        played.events,
        played.waits,
        played.before,
    )
    page = config.pages[display.home]
    target = Target(display.id, display.width, display.height)
    size = (page.width, canvas_height(page, target))
    theme = config.theme(display.id)
    drawing = draw_chart(chart, theme, size, config.defs.style.key_height, args.chart_page - 1)
    return chart_document(drawing, alert, theme, target, size)


def render_time(state: StateSnapshot, given: str | None) -> datetime:
    """When to render a states dump at: ``given`` (ISO 8601; UTC if it has no zone),
    else the dump's newest report, so staleness, averaging and ages judge it as of
    when it was taken; the wall clock for a dump without report times."""
    if given is not None:
        try:
            when = datetime.fromisoformat(given)
        except ValueError:
            raise ValueError(f"--now: not an ISO 8601 time: {given!r}") from None
        return when if when.tzinfo else when.replace(tzinfo=UTC)
    reports = [e.reported for e in state.values() if e.reported is not None]
    return max(reports, default=datetime.now(UTC))


def _played(args: argparse.Namespace) -> tuple[Config, Scenario, datetime, timedelta | None]:
    """The config, scenario (with ``--action``'s steps), start and ``--until`` that
    ``simulate`` and ``record`` play; exits with a message when one is wrong."""
    try:
        config = load_config(args.config)
        scenario = load_scenario(args.scenario)
    except ConfigError as exc:
        raise SystemExit(str(exc)) from None
    if args.action is not None:
        if args.action not in scenario.actions:
            known = ", ".join(scenario.actions) or "none"
            raise SystemExit(f"no action {args.action!r}; expected: {known}")
        scenario = with_action(scenario, args.action)
    if unknown := unknown_ids(config, scenario):
        raise SystemExit(f"{args.scenario}: unknown alerts {', '.join(unknown)}")
    until = None
    if args.until is not None and (until := parse_duration(args.until)) is None:
        raise SystemExit(f"--until: not a duration: {args.until!r}")
    try:
        start = render_time(scenario.base, args.start)
    except ValueError as exc:
        raise SystemExit(str(exc).replace("--now", "--start")) from None
    return config, scenario, start, until


def cmd_simulate(args: argparse.Namespace) -> int:
    """``mfdhome simulate``: run a scenario through the alerts on a simulated clock."""
    config, scenario, start, until = _played(args)
    if not args.verbose:  # the timeline says it
        logging.getLogger("mfdhome.server.runtime").setLevel(logging.WARNING)
    result = simulate(config, scenario, start, until)
    print(result)
    if result.failures:
        print(f"{result.failures} expectations failed", file=sys.stderr)
        return 1
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    """``mfdhome record``: play a scenario to each display's PNG frames and a GIF."""
    config, scenario, start, until = _played(args)
    displays = args.display or list(config.displays)
    if unknown := [d for d in displays if d not in config.displays]:
        raise SystemExit(f"no display {', '.join(unknown)}; expected: {', '.join(config.displays)}")
    if not args.verbose:
        logging.getLogger("mfdhome.server.runtime").setLevel(logging.WARNING)
    name = Path(args.scenario).stem + (f"-{args.action}" if args.action else "")
    out = Path(args.output or f"record-{name}")
    for display_id, shots in frames(config, scenario, start, displays, until).items():
        write(shots, out / display_id, out / f"{display_id}.gif")
        print(f"{out / display_id}.gif: {len(shots)} frames", file=sys.stderr)
    return 0


def _write_image(config: Config, display: Display, svg: str, path: str | None) -> int:
    """Write ``svg`` as the display gets it: PNG for one with a panel, else SVG."""
    if display.panel is None:
        output = Path(path or f"{display.id}.svg")
        output.write_text(svg, encoding="utf-8")
    else:
        output = Path(path or f"{display.id}.png")
        background = config.theme(display.id).background
        output.write_bytes(rasterize(svg, PANELS[display.panel], background))
    print(f"wrote {output}", file=sys.stderr)
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """``mfdhome render``: render one display once, as PNG (with a panel) or SVG."""
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    display = config.displays.get(args.display)
    if display is None:
        print(
            f"no display {args.display!r}; expected: {', '.join(config.displays)}", file=sys.stderr
        )
        return 1
    if args.chart is not None:
        return _write_image(config, display, _draw_chart(config, display, args), args.output)
    state = load_fixture(args.states) if args.states else {}
    try:
        now = render_time(state, args.now)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    runtime = Runtime(config)
    runtime.update(state, now)
    if args.page is not None and not runtime.select(display.id, args.page):
        print(f"display {display.id!r} cannot show page {args.page!r}", file=sys.stderr)
        return 1
    stamp = None if display.panel is None else stamp_text(now, display.average)
    return _write_image(config, display, runtime.render(display.id, stamp), args.output)


#: The example house and demo, in a source checkout or the standalone image.
EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def frozen_states(config: str) -> StateSnapshot:
    """Home Assistant's states now (with the statistics ``config`` reads), to start a
    scenario from (``serve --freeze``)."""
    try:
        stats = statistics(load_config(config))
    except ConfigError:
        stats = frozenset()
    snapshot = snapshot_from_ha_states(asyncio.run(fetch_states(stats)))
    logger.info("froze %d states from Home Assistant", len(snapshot))
    return snapshot


def cmd_serve(
    args: argparse.Namespace, pull: Callable[[], None] | None = None, pull_every: float = 0.0
) -> int:
    """``mfdhome serve``: run the live display server (from HA, a states file or a
    scenario). ``pull`` updates the config's repository every ``pull_every`` seconds."""
    config = args.config or os.environ.get("MFD_CONFIG")
    scenario_path = args.scenario
    if args.demo:
        if args.config or args.states or args.scenario:
            raise SystemExit("--demo serves the example house: give no config or states")
        if not (EXAMPLES / "demo").is_dir():
            raise SystemExit(f"no example house at {EXAMPLES} (a source checkout or the image)")
        config, scenario_path = str(EXAMPLES / "config"), str(EXAMPLES / "demo" / "demo.yaml")
    if not config:
        raise SystemExit("give a config directory (argument or MFD_CONFIG)")
    if (args.freeze or args.speed != 1.0) and not scenario_path:
        raise SystemExit("--freeze and --speed play a scenario: give --scenario")
    source: StateSource | None = None
    url = token = None
    try:
        if args.states:
            source = StaticSource(load_fixture(args.states))
        elif scenario_path:
            scenario = load_scenario(scenario_path)
            if args.freeze:
                scenario = replace(scenario, base=frozen_states(config))
            # as of the states' newest report, as simulate and render judge a dump
            start = render_time(scenario.base, None)
            source = ScenarioSource(scenario, speed=args.speed, start=start)
        else:
            url, token = ha_credentials()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    except ValueError as exc:  # a bad --speed
        print(exc, file=sys.stderr)
        return 1
    live = source is None  # offline sources keep their board in memory
    asyncio.run(
        serve(
            config,
            url,
            token,
            source=source,
            host=args.host,
            port=args.port,
            board_path=args.board or ("var/board.json" if live else None),
            history_path=args.history or ("var/history.jsonl" if live else None),
            history_days=args.history_days,
            display_token=os.environ.get("MFD_DISPLAY_TOKEN") or None,
            pull=pull,
            pull_every=pull_every,
            events=args.events,
        )
    )
    return 0


def cmd_edit(args: argparse.Namespace) -> int:
    """``mfdhome edit``: the config builder, on this machine only. It draws with Home
    Assistant's states as of its start, or without data if it can't read them."""
    directory = Path(args.config)
    if not directory.is_dir():
        raise SystemExit(f"no such config directory: {directory}")
    state: StateSnapshot = {}
    try:
        state = load_fixture(args.states) if args.states else frozen_states(args.config)
    except SystemExit as exc:
        logger.warning("drawing without data: %s", exc)
    app = create_editor(directory, state, render_time(state, None))
    print(f"editing {directory} on http://localhost:{args.port}/ (Ctrl+C to stop)")
    web.run_app(app, host="127.0.0.1", port=args.port, print=None, access_log=None)
    return 0


def cmd_relay(args: argparse.Namespace) -> int:
    """``mfdhome relay``: forward this machine's port to another mfdhome server."""
    host, sep, port = args.target.rpartition(":")
    target = (host, int(port)) if sep and port.isdigit() else (args.target, 8099)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run_relay(*target, args.host, args.port))
    return 0


def cmd_addon(args: argparse.Namespace) -> int:
    """``mfdhome addon``: run as a Home Assistant add-on: read its options, sync the
    house config from git, then serve with the board and history in its data."""
    options = read_options(Path(args.options))
    data = Path(args.data)
    config, pull = sync_config(options, Path(args.config_dir), data)
    if options.display_token:
        os.environ["MFD_DISPLAY_TOKEN"] = options.display_token
    every = options.config_poll.total_seconds()
    return cmd_serve(parser().parse_args(serve_args(config, data)), pull, every)


def parser() -> argparse.ArgumentParser:
    """The ``mfdhome`` argument parser."""
    p = argparse.ArgumentParser(prog="mfdhome", description=__doc__)
    p.add_argument("-v", "--verbose", action="store_true", help="log debug output")
    sub = p.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="validate a config directory")
    check.add_argument("config", help="config directory (defs.yaml, alerts.yaml, pages/)")
    source = check.add_mutually_exclusive_group()
    source.add_argument("--states", help="also report entities missing from this states dump")
    source.add_argument("--ha", action="store_true", help="also report entities missing from HA")
    check.add_argument(
        "--placeholders", action="store_true", help="list placeholder entities and their uses"
    )
    check.set_defaults(run=cmd_check)

    alerts = sub.add_parser("alerts", help="list a config's alerts as a Markdown table")
    alerts.add_argument("config", help="config directory")
    alerts.add_argument("-o", "--output", help="file to write (default: stdout)")
    alerts.set_defaults(run=cmd_alerts)

    dump = sub.add_parser("dump-states", help="write Home Assistant's current states as JSON")
    dump.add_argument("-o", "--output", help="file to write (default: stdout)")
    dump.add_argument("--scrub", action="store_true", help="drop identifying data")
    dump.add_argument("--config", help="also store the statistics this config reads")
    dump.set_defaults(run=cmd_dump_states)

    history = sub.add_parser(
        "dump-history", help="write the recent history of what alerts read as JSON"
    )
    history.add_argument("config", help="config directory")
    history.add_argument("alert", nargs="+", help="alert id (NAME.INSTANCE for an instance)")
    history.add_argument("--span", default="24h", help="how far back to go (default: 24h)")
    history.add_argument(
        "-o", "--output", default="history.json", help="file to write (default: history.json)"
    )
    history.set_defaults(run=cmd_dump_history)

    render = sub.add_parser(
        "render", help="render a display once: PNG for one with a panel, SVG otherwise"
    )
    render.add_argument("config", help="config directory")
    render.add_argument("display", help="display id from displays.yaml")
    render.add_argument("--states", help="HA states dump to render (default: no data)")
    render.add_argument("--page", help="page to show (default: the display's home page)")
    render.add_argument(
        "--now", help="render as of this ISO 8601 time (default: the dump's newest report)"
    )
    render.add_argument("--chart", metavar="ALERT", help="draw this alert's strip chart instead")
    render.add_argument(
        "--chart-page", type=int, default=1, help="which page of the chart's strips (default: 1)"
    )
    render.add_argument("--history", help="the chart's data, from 'dump-history'")
    render.add_argument("--span", default="6h", help="how much time the chart shows (default: 6h)")
    render.add_argument("-o", "--output", help="file to write (default: <display>.png or .svg)")
    render.set_defaults(run=cmd_render)

    sim = sub.add_parser("simulate", help="run a scenario through the alerts on a simulated clock")
    sim.add_argument("config", help="config directory")
    sim.add_argument("scenario", help="scenario file (as for 'serve --scenario')")
    rec = sub.add_parser(
        "record", help="play a scenario to each display's PNG frames and an animated GIF"
    )
    rec.add_argument("config", help="config directory")
    rec.add_argument("scenario", help="scenario file (as for 'serve --scenario')")
    rec.add_argument(
        "--display", action="append", help="record this display (repeatable; default: all)"
    )
    rec.add_argument("-o", "--output", help="folder to write (default: record-<scenario>)")
    for played in (sim, rec):
        played.add_argument(
            "--action", help="play this action (a demo button) once, after the scenario's steps"
        )
        played.add_argument(
            "--until", help="run this long (90s, 15m, 2h; default: until it settles)"
        )
        played.add_argument(
            "--start", help="start at this ISO 8601 time (default: the states' newest report)"
        )
    sim.set_defaults(run=cmd_simulate)
    rec.set_defaults(run=cmd_record)

    serve = sub.add_parser(
        "serve", help="serve live displays (from HA_URL/HA_TOKEN, --states or --scenario)"
    )
    serve.add_argument("config", nargs="?", help="config directory (default: MFD_CONFIG)")
    serve.add_argument("--host", default="0.0.0.0", help="address to listen on (LAN only)")
    serve.add_argument("--port", type=int, default=8099)
    offline = serve.add_mutually_exclusive_group()
    offline.add_argument("--states", help="serve this states dump instead of Home Assistant")
    offline.add_argument("--scenario", help="replay this scenario file instead of Home Assistant")
    offline.add_argument(
        "--demo", action="store_true", help="the example house with its demo page (/demo)"
    )
    serve.add_argument(
        "--speed", type=float, default=1.0, help="play the scenario this many times faster"
    )
    serve.add_argument(
        "--freeze",
        action="store_true",
        help="start the scenario from Home Assistant's states now (HA_URL/HA_TOKEN)",
    )
    serve.add_argument(
        "--events",
        action="store_true",
        help="fire alert changes as Home Assistant events (the add-on does; one server only)",
    )
    serve.add_argument(
        "--board",
        help="where to keep the alert board (default: var/board.json; in memory offline)",
    )
    serve.add_argument(
        "--history",
        help="where to keep the alert history (default: var/history.jsonl; in memory offline)",
    )
    serve.add_argument(
        "--history-days",
        type=int,
        default=HISTORY_DAYS,
        help=f"days of alert history to keep (default {HISTORY_DAYS})",
    )
    serve.set_defaults(run=cmd_serve)

    edit = sub.add_parser("edit", help="edit a config's pages in a browser, beside a drawing")
    edit.add_argument("config", help="config directory")
    edit.add_argument("--states", help="draw with this states dump instead of Home Assistant's")
    edit.add_argument("--port", type=int, default=8098)
    edit.set_defaults(run=cmd_edit)

    relay = sub.add_parser(
        "relay", help="forward this machine's port to another mfdhome server (over a VPN)"
    )
    relay.add_argument("target", help="the server to forward to: HOST or HOST:PORT (port 8099)")
    relay.add_argument("--host", default="0.0.0.0", help="address to listen on")
    relay.add_argument("--port", type=int, default=8099)
    relay.set_defaults(run=cmd_relay)

    addon = sub.add_parser("addon", help="run as a Home Assistant add-on (in its container)")
    addon.add_argument("--options", default="/data/options.json", help="the add-on's options")
    addon.add_argument("--config-dir", default="/config", help="the add-on's config folder")
    addon.add_argument("--data", default="/data", help="the add-on's private data folder")
    addon.set_defaults(run=cmd_addon)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``mfdhome`` command."""
    args = parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    result: int = args.run(args)
    return result
