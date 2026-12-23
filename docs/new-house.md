# Starting a house config

A house config is four kinds of YAML file, kept in its own (private) git
repository, apart from this library:

| File | Holds | Reference |
|---|---|---|
| `displays.yaml` | Each display: theme, size, home page, selectable pages, e-paper panel | [displays.md](config/displays.md) |
| `alerts.yaml` | Systems, alerts, links, logged entities | [alerts.md](config/alerts.md) |
| `defs.yaml` | Shared thresholds, maps, named conditions, `stale_after`, `average` | [defs.md](config/defs.md) |
| `pages/*.yaml` | One page each: elements on a 1000 × 600 canvas | [pages.md](config/pages.md), [symbols.md](config/symbols.md) |

## 1. Tools

Python 3.14, on any machine that reaches Home Assistant. Install the
release your add-on runs:

```bash
pipx install "git+https://github.com/mattkab2/MfdHome@v<version>"   # or pip, in a venv
```

## 2. Start from the starter

```bash
git clone --depth 1 https://github.com/mattkab2/MfdHome /tmp/mfdhome
mkdir -p ~/house/config ~/house/fixtures && cd ~/house && git init
cp -r /tmp/mfdhome/examples/starter/. config/
printf '.env\n' > .gitignore
```

Commands read `HA_URL` and `HA_TOKEN` (a long-lived token) from the
environment or from `.env` in the current directory; keep it out of git.

[`examples/starter/`](../examples/starter/): one tablet, a status page (every
alert as a tile), a power page (grid, meter, battery, loads), the alert log,
three alerts and a `states.json` to run it without Home Assistant. Run it as
is first:

```bash
mfdhome serve config --states config/states.json    # http://localhost:8099/
```

[`examples/config/`](../examples/config/) is a full house (electrical with
solar and a transfer switch, water, HVAC, security floorplan, network) to
copy pages and patterns from.

## 3. Your entities

```bash
mfdhome dump-states -o fixtures/house.json --scrub
```

`--scrub` keeps states, units, classes and the attributes pages read; names
and people go. Commit the dump: it is what you build and test against.

Replace the starter's entity ids with yours. Conventions mfdhome expects
([entities.md](entities.md)):

- Grid power positive = importing; battery power positive = charging. Flip
  a sensor with `bind: {power: {entity: ..., scale: -1}}`.
- `unit` and `scale` convert on binding (`{entity: sensor.x, scale: 0.001, unit: kW}`).
- Readings that hold steady (a full battery's charge, a load at 0 W) need a
  stale group with a reading of the same device that changes often
  ([Stale data](config/defs.md#stale-data)); without one, leave them without a limit.

## 4. Check and look

```bash
mfdhome check config --states fixtures/house.json   # errors with file:line; entities not in the dump
mfdhome check config --ha                           # the same against live Home Assistant
mfdhome serve config --states fixtures/house.json   # the pages, alerts and keys, offline
mfdhome render config tablet --states fixtures/house.json --page power   # one SVG/PNG
```

`serve --scenario FILE` replays timed changes (an outage, a leak) to watch
alerts latch, the banner and the log: see [running.md](running.md#developing-without-home-assistant).

## 5. Grow it

- Pages: symbols are placed at `at: [x, y]`, lines join their named ports,
  status comes from rules or alerts. Keep the bottom 40 units clear (banner
  and soft keys). Every symbol: [symbols.md](config/symbols.md); every option: [pages.md](config/pages.md).
- Alerts: pick severities with [Choosing a severity](config/alerts.md#choosing-a-severity);
  `for:` debounces, `levels` gives one alert two severities, `each:` one per
  sensor, `links:` freeze alerts behind a dead controller.
- Time of day: a Home Assistant Schedule helper in a condition
  ([Time of day](config/alerts.md#time-of-day)).
- An e-paper panel: a display with `panel:` ([running.md](running.md#e-paper-displays),
  ESPHome example included).

## 6. Deploy

Push the repository (GitHub, private), then install the Home Assistant
add-on and point it at the repository with a read-only deploy key:
[addon/DOCS.md](../addon/DOCS.md). The add-on pulls every `config_poll`
(default 5 minutes) and reloads the config when it changes; a config that
doesn't load is logged and the previous one keeps serving. Run
`mfdhome check` before every push.

Without the add-on, run the standalone image or `mfdhome serve` on any host:
[running.md](running.md#standalone-image).
