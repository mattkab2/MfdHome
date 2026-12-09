# Roadmap: 1.0

**1.0 means friends can install and test it**: people who know the owner and
talk to them regularly, experienced with Home Assistant and software. Config
formats may still break after 1.0 (with a changelog note). Docs are complete,
terse and information-dense, written for that audience.

The previous roadmap (water, HVAC and security pages) is complete; see git
history for it.

## Milestones

| Release | Milestone | Delivers |
|---|---|---|
| 0.6 | Alert lifecycle | Severity held on the board (`levels`, `escalate`); `clear:` conditions; `links:` / `requires:` |
| 0.7 | Page authoring | Labels clear of diagonal lines (`route: straight`); generator, EV charger, humidifier and appliance symbols |
| 0.8 | Live config | Reload the config without restarting |
| 0.9 | Friend-ready | Complete docs; install and config-repo setup for a new house |
| 0.10 | House pages | `mirror` for HVAC symbols; group frames over lines (`over_lines`); humidifier air ports and water panel; 0.10.1: frames mask the lines beneath, `radon` readout |
| 0.11 | Resilient startup | A config that fails at startup doesn't stop the server; 96-wide tiles (labels of 8 characters, nine band slots); touch acknowledgement on e-paper |
| 1.0 | Release | Friends install it |
| later | | User-defined glyphs (low priority) |

Order: as listed. 0.6 touches the alert state machine three ways, so it is
designed once, severity first.

## 0.6 Alert lifecycle

### Severity that changes (`levels`, `escalate`)

An alert's severity moves from its definition to its state on the board;
everything that reads severity (color, latching, banner and ACK order, `+N`,
log) reads the state's.

```yaml
- id: battery
  system: BATT
  message: BATTERY
  short: SOC
  levels:                               # ranges on one value
    - {severity: caution, short: LOW, when: [{entity: sensor.soc, le: 25}]}
    - {severity: warning, short: CRIT, when: [{entity: sensor.soc, le: 10}]}
  escalate: {after: 30m, to: warning}   # or: raise the severity with time
```

- Rising to a higher severity needs a new acknowledgement and logs an
  ESCALATED row.
- While unacknowledged, the highest severity reached stays shown (like a
  latch), even if the value falls back.
- Advisories never escalate (neither by `levels` nor by `escalate`).
- `each` instances may take `levels` / `escalate`.

### Separate clear threshold (`clear:`)

Optional condition: once raised, an alert clears only when `clear` holds
(`gt: 80` raises, `clear: [{entity: ..., lt: 75}]` clears). Without it, an
alert clears when its condition stops holding, as now. Combines with `for:`.

### Dependencies (`links:`, `requires:`)

```yaml
links:
  zwave: {when: [{entity: sensor.zwave_status, eq: ready}]}
  unifi: {when: [{entity: sensor.kadath_state, eq: connected}]}
alerts:
  - id: switch_offline
    requires: [unifi]
```

- While a required link is down, the alert is frozen: no raise, no clear,
  no log rows (as alerts are while Home Assistant is disconnected). Its
  conditions must hold afresh once the link is back.
- Frozen tiles keep their last known look.
- A link going down is an ordinary alert, written like any other.
- Replaces hand-written "the upstream device is up" conditions.

### Not in the library: time of day

Schedules come from Home Assistant: a Schedule helper
(`{entity: schedule.night, eq: "on"}`) in an alert's condition. Element
coloring that depends on time goes through such an alert
(`status: {alerts: [...]}`). Documented in 0.9; no library change.

## 0.7 Page authoring

- **Direct lines** already exist as `route: straight` (one segment, diagonal
  if need be). Checked on diagonals: patterns, harpoons, tags and no-data
  dots follow any angle; labels centered beside a slanted segment ran into
  it and now take the open corner.
- **More built-in symbols**: `generator`, `ev_charger`, `humidifier`,
  `appliance` (generic, with a code; runs on states or a power threshold).
  Same rules as existing symbols: fixed shapes, registry channels and
  ports, status by theme.

## 0.8 Live config

Reload the config without restarting, when its files change and hold still
for one 30 s check; the add-on pulls the house repo every `config_poll`
(default 5m). Board, history, holds, averaging samples, pages and locks
carry over; alerts no longer defined drop, as on a restart. A bad config is
logged and the old one keeps serving; a failed pull warns once per outage.

## 0.9 Friend-ready

- `docs/new-house.md`: install from a release tag, copy `examples/starter/`
  (minimal, runs offline), dump and bind entities, check, deploy.
- Standalone image documented in `running.md`; time of day via Schedule
  helpers in `page-schema.md`; releasing in `docs/releasing.md`.
- Docs checked against the code; `tests/test_docs.py` keeps every config
  key, symbol and channel in the reference.

## 0.11 Resilient startup

Until 0.11 a config that failed to load at startup exited the server.
Under the add-on that became a crash loop: the Supervisor's watchdog gives up and
left the add-on in `error`, so it never pulled the fix and needed a manual
start. Seen when 0.10.0 removed the humidifier's `duct` port while the
house config still used it.

- A config that fails at startup is logged and the server comes up anyway:
  every display gets an error page naming the file, line and problem
  (e-paper panels a rendered image of it), not a closed port.
- The config watch and the add-on's `config_poll` pulls keep running; the
  first config that loads replaces the error page, as a live reload does.
- Exit only for what a config can't fix: bad command-line arguments, a port
  in use. A failed first clone in the add-on is retried by the pulls.
- `mfdhome check` and `render` still fail on a bad config.

## Later

- **User-defined glyphs**: a `glyphs:` library of simple shapes (rect,
  circle, line, path, text) in a unit box, with ports, a `state` channel and
  a state map; the renderer applies theme weights, colors and patterns.
  Glyphs don't contain other glyphs.
- CLAUDE.md "Future work" items stay unscheduled.
