"""The ``mfdhome`` command line: check configs, list their alerts, dump HA states,
simulate scenarios, render and serve displays, and run as a Home Assistant add-on.

Set ``MFD_DISPLAY_TOKEN`` to require ``?token=...`` on display URLs.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp

from mfdhome.config import ConfigError, load_config
from mfdhome.config.catalogue import catalogue
from mfdhome.config.inventory import entity_uses, statistics
from mfdhome.config.load import load_scenario
from mfdhome.config.schema import parse_duration
from mfdhome.model.state import StateSnapshot, snapshot_from_ha_states
from mfdhome.render.page import hidden_arrows
from mfdhome.render.panels import PANELS
from mfdhome.render.raster import rasterize
from mfdhome.server.addon import read_options, serve_args, sync_config
from mfdhome.server.app import serve
from mfdhome.server.images import stamp_text
from mfdhome.server.runtime import HISTORY_DAYS, Runtime
from mfdhome.simulate import simulate, unknown_ids
from mfdhome.sources.fixture import load_fixture
from mfdhome.sources.ha import HomeAssistant, Wanted
from mfdhome.sources.scenario import ScenarioSource, StateSource, StaticSource
from mfdhome.themes.builtin import THEMES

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


async def fetch_states(stats: Wanted = ()) -> list[dict[str, Any]]:
    """Every current HA state, plus ``stats`` (statistics, keyed ``entity#kind/window``),
    in the ``/api/states`` shape."""
    url, token = ha_credentials()
    async with aiohttp.ClientSession() as session:
        snapshot = await HomeAssistant(url, token, session).states_once(stats)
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
    for page_id, page in config.pages.items():
        for note in hidden_arrows(page, THEMES["lcd"]):
            print(f"warning: page {page_id!r}: {note}")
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


def cmd_simulate(args: argparse.Namespace) -> int:
    """``mfdhome simulate``: run a scenario through the alerts on a simulated clock."""
    try:
        config = load_config(args.config)
        scenario = load_scenario(args.scenario)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    unknown = unknown_ids(config, scenario)
    if unknown:
        print(f"{args.scenario}: unknown alerts {', '.join(unknown)}", file=sys.stderr)
        return 1
    until = None
    if args.until is not None:
        until = parse_duration(args.until)
        if until is None:
            print(f"--until: not a duration: {args.until!r}", file=sys.stderr)
            return 1
    try:
        start = render_time(scenario.base, args.start)
    except ValueError as exc:
        print(str(exc).replace("--now", "--start"), file=sys.stderr)
        return 1
    if not args.verbose:  # the timeline says it
        logging.getLogger("mfdhome.server.runtime").setLevel(logging.WARNING)
    result = simulate(config, scenario, start, until)
    print(result)
    if result.failures:
        print(f"{result.failures} expectations failed", file=sys.stderr)
        return 1
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """``mfdhome render``: render one display once, as PNG (e-paper) or SVG."""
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
    if display.panel is None:
        output = Path(args.output or f"{display.id}.svg")
        output.write_text(runtime.render(display.id), encoding="utf-8")
    else:
        output = Path(args.output or f"{display.id}.png")
        svg = runtime.render(display.id, stamp_text(now, display.average))
        background = THEMES[display.theme].background
        output.write_bytes(rasterize(svg, PANELS[display.panel], background))
    print(f"wrote {output}", file=sys.stderr)
    return 0


def cmd_serve(
    args: argparse.Namespace, pull: Callable[[], None] | None = None, pull_every: float = 0.0
) -> int:
    """``mfdhome serve``: run the live display server (from HA, a states file or a
    scenario). ``pull`` updates the config's repository every ``pull_every`` seconds."""
    config = args.config or os.environ.get("MFD_CONFIG")
    if not config:
        raise SystemExit("give a config directory (argument or MFD_CONFIG)")
    source: StateSource | None = None
    url = token = None
    try:
        if args.states:
            source = StaticSource(load_fixture(args.states))
        elif args.scenario:
            source = ScenarioSource(load_scenario(args.scenario))
        else:
            url, token = ha_credentials()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    asyncio.run(
        serve(
            config,
            url,
            token,
            source=source,
            host=args.host,
            port=args.port,
            board_path=args.board,
            history_path=args.history,
            history_days=args.history_days,
            display_token=os.environ.get("MFD_DISPLAY_TOKEN") or None,
            pull=pull,
            pull_every=pull_every,
        )
    )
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

    render = sub.add_parser(
        "render", help="render a display once: PNG for e-paper panels, SVG otherwise"
    )
    render.add_argument("config", help="config directory")
    render.add_argument("display", help="display id from displays.yaml")
    render.add_argument("--states", help="HA states dump to render (default: no data)")
    render.add_argument("--page", help="page to show (default: the display's home page)")
    render.add_argument(
        "--now", help="render as of this ISO 8601 time (default: the dump's newest report)"
    )
    render.add_argument("-o", "--output", help="file to write (default: <display>.png or .svg)")
    render.set_defaults(run=cmd_render)

    sim = sub.add_parser("simulate", help="run a scenario through the alerts on a simulated clock")
    sim.add_argument("config", help="config directory")
    sim.add_argument("scenario", help="scenario file (as for 'serve --scenario')")
    sim.add_argument("--until", help="run this long (90s, 15m, 2h; default: until it settles)")
    sim.add_argument(
        "--start", help="start at this ISO 8601 time (default: the states' newest report)"
    )
    sim.set_defaults(run=cmd_simulate)

    serve = sub.add_parser(
        "serve", help="serve live displays (from HA_URL/HA_TOKEN, --states or --scenario)"
    )
    serve.add_argument("config", nargs="?", help="config directory (default: MFD_CONFIG)")
    serve.add_argument("--host", default="0.0.0.0", help="address to listen on (LAN only)")
    serve.add_argument("--port", type=int, default=8099)
    offline = serve.add_mutually_exclusive_group()
    offline.add_argument("--states", help="serve this states dump instead of Home Assistant")
    offline.add_argument("--scenario", help="replay this scenario file instead of Home Assistant")
    serve.add_argument("--board", default="var/board.json", help="where to keep the alert board")
    serve.add_argument(
        "--history", default="var/history.jsonl", help="where to keep the alert history"
    )
    serve.add_argument(
        "--history-days",
        type=int,
        default=HISTORY_DAYS,
        help=f"days of alert history to keep (default {HISTORY_DAYS})",
    )
    serve.set_defaults(run=cmd_serve)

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
