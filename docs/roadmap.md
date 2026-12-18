# Roadmap: 1.0

**1.0 means friends can install and test it**: people who know the owner and
talk to them regularly, experienced with Home Assistant and software. Docs
are complete, terse and information-dense, written for that audience.

**1.0 freezes the config format** (decided 2026-12-15): 1.x adds keys and
keeps old ones loading. Keeping development and releases moving comes
first, so a break is still allowed in 1.x when holding it would stall
them, with a changelog note and an upgrade-guide entry. 0.16 is the place
for breaks.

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
| 0.12 | House data | Zero bridging; values from HA's statistics (today's total, a window's mean); age condition; thresholds as a fraction of another value; offline render at the dump's time |
| 0.13 | House feedback | Junction dots off (`style: {junctions: none}`), with clean joins where cased lines meet; flow arrows off or placed per line (`flow: {arrow: ...}`); advisories escalate (an advisory level, `escalate` on an advisory); alert tiles show severity dots and a CLR column (108 x 48, 7 characters a line) |
| 0.14 | Simulation and demo | 0.14.0: per-instance severity and hold; placeholders (`defs.yaml`); `mfdhome alerts`. Then `mfdhome simulate` (scripted timelines through the alert engine, with expectations); a demo house with a control page, and `mfdhome record` |
| 0.15 | Customization | User-defined glyphs; `mirror` on every asymmetric symbol; per-element port offsets |
| 0.16 | Simpler config | A pass over every config file so a dedicated person can write one by hand. 0.16.1: held conditions (`for:` on a named condition). 0.16.2: a cabinet's blower from a condition |
| 0.17 | Style | Layout sizes and theme colors from the config, in the simplified format |
| 0.18 | Docs and examples | Every doc and example tightened: shorter, one way to say each thing |
| 1.0 | Release | Friends install it |

Order: as listed. 0.6-0.11 are in git history and the changelog; 0.12-0.17
are released (0.17.0 on 2026-12-18; their notes below stay until the 0.18
docs pass). The config pass comes before `style:` so the new keys follow its
rules, and the docs pass comes last because every change before it rewrites
docs.

## 0.12 House data

Gaps a real house hit (2026-12): counters read faster than they refresh,
daily totals, sensors that sleep, limits that follow a link's speed.

### Zero bridging (`bridge_zero`)

Some integrations poll faster than a device refreshes its counters, so every
other reading is 0 (a switch port's rate). The live view flickers and averages
read about half.

```yaml
bridge_zero:                 # defs.yaml only, per entity
  sensor.switch_port_3_rx: 60s
```

A reading of exactly 0 within the limit after the entity's last non-zero
reading counts as that reading; a real drop to 0 shows once the limit
passes. Applied in `sources/` before staleness and averaging, so pages,
averages and alerts all see the bridged value. A small memory of each
entity's last non-zero reading, passed in and returned (no clock inside).

### Values from HA's statistics (`stat`, `window`)

```yaml
bind: {value: {entity: sensor.gas_meter_reading, stat: change, window: today}}
when: [{entity: sensor.indoor_humidity, stat: mean, window: 24h, lt: 25}]
```

- `stat`: `change` (a total's use over the window), `mean`, `min`, `max`.
  `window`: `today`, `week`, `month` (calendar, in HA's time zone) or a
  duration (`24h`, `7d`).
- The server asks HA (`recorder/statistic_during_period`) for each
  (entity, stat, window) the config uses: at start, every 5 minutes, and
  after a config reload. Results enter the snapshot as values of their own;
  a reference reads them like any value, in bindings and conditions.
- Unavailable until fetched, and for an entity HA keeps no statistics for
  (no `state_class`): `check` warns about those.
- `dump-states` stores them, so `render` and `check` work offline.

### Age condition (`older_than`)

```yaml
when: [{entity: sensor.door_sensor_last_seen, older_than: 25h}]
```

True when the value (a timestamp state or attribute) is older than the limit
at evaluation time; false when missing or not a timestamp. Conditions get
the evaluation time from their caller (the runtime's clock for alerts, the
render time for status), so render stays pure. For a sleeping battery sensor
whose last contact is a timestamp; `stale_after` stays for entities that
only go quiet.

### Thresholds as a fraction of another value (`scale`)

```yaml
when: [{entity: sensor.port_8_rx, gt: {entity: sensor.port_8_link_speed, scale: 0.8}}]
```

A compared value takes `scale` (multiplied first) beside `offset` (added
after): 80% of whatever the link negotiated. Both values must be in the same
unit; give `scale` on the reference to convert.

### Offline render at the dump's time

`render --states` judges staleness, averaging windows and ages at the dump's
newest report time, not the wall clock (a dump 20 minutes old showed every
5-minute stale group as no data). `--now` overrides.

## 0.13 House feedback

Small changes a real house asked for (2026-12-12). Comes first: the house
pages and alerts are in daily use.

### Junction dots off (`style: junctions`)

Nodes with three or more lines draw a dot. A house can turn them off:

```yaml
style:                       # defs.yaml; the first key of 0.15's style block
  junctions: none            # dot (default) | none
```

- With `none`, lines meeting at a node join cleanly: every casing first,
  then every bore and core, so no wall end crosses an open bore (today
  the dot hides the seams). Tees, crosses and elbows; status patterns
  (dashed, hatched, dotted) still read up to the joint.
- A node where every line has no data shows nothing extra (the dotted
  walls say it).
- Snapshot tests for a tee and a cross per theme, dots on and off.

### Flow arrows off or placed (`flow: arrow`)

Every flowing line gets a harpoon, placed by its readouts or tag. On short
runs between pieces of equipment (a condenser's refrigerant line, a filter
into an air handler) it adds nothing, and a line passing under a group
frame (a return riser) can have it hidden.

```yaml
flow: {when: [{use: main_running}], arrow: false}          # no harpoon; the core still shows flow
flow: {when: [{use: main_running}], arrow: {along: 0.8}}   # placed like a tag (fraction of the length)
```

- `false` drops the harpoon (both, on a two-way line); the solid core
  still shows flow, and readouts keep their places.
- `along` centers it at that fraction of the line's length, sliding along
  the leg so it never wraps a bend, as today; readouts stay where they are.
- `check` warns when a harpoon falls under a group frame drawn over lines.

### Advisories escalate

Reverses "an advisory never escalates" (0.6). One alert can then follow
one thing from information to attention, instead of two alerts with
disjoint bands (radon above 2.7 pCi/L, and at 4 or more).

```yaml
- id: radon
  system: AQI
  message: RADON ELEVATED
  short: RADON
  levels:
    - {severity: advisory, when: [{entity: sensor.radon_1y, gt: 2.7}]}
    - {severity: caution, message: RADON HIGH, short: RADON HI,
       when: [{entity: sensor.radon_1y, ge: 4}]}
- id: door_open
  severity: advisory
  escalate: 2h               # a caution once open that long
  ...
```

- `levels` may start with an advisory (still one level per severity).
  `escalate` is allowed on an advisory or a caution and steps one
  severity up from the alert's lowest level, once, timed from the raise.
- Latching, acknowledgement and the banner follow the severity shown, as
  now: an advisory that rises needs acknowledging, latches at the highest
  severity reached, and once acknowledged follows its level down silently.
  An alert that never rises above advisory behaves exactly as today.
- Log rows take the wording of the severity shown at that event: START
  for an advisory raise, ESCALATED, then CLEARED (or END, if it was back
  at advisory). Flapping folds as today.
- Load errors that go: "an advisory level" and "`escalate` on anything but
  a caution". `escalate` on a warning stays an error.
- Docs: page-schema.md (Levels, Combining options, Choosing a severity),
  CLAUDE.md's severity decision; state-machine and log tests for
  advisory → caution by level and by time.

### Alert tiles: severity dots and a CLR column

Dark tiles don't say how bad an alert can get, and the alerts page reads
plain, most of all on monochrome e-paper. Settled with mocks (2026-12-12).

- **Severity dots** in a column on the tile's left: one, two or three dots
  stacked bottom-up, the count the highest severity the alert can reach
  (its levels, plus one step with `escalate`). Lit, they fill up to the
  severity shown, so an alert with room to escalate shows hollow dots
  above the filled ones (BATT LO lit as a caution: two of three filled).
  Dark, they're drawn in the dim color (color stays for lit status); on a
  filled tile in its text color. A `+N` tile shows the worst it counts.
  Dots centered in the column (19 wide), 7 across, 12 apart vertically.
- **CLR in a matching column on the right**, rotated (reading bottom to
  top), instead of the top-right corner; the label stays centered on the
  tile and a two-line label no longer drops.
- **Tiles 108 x 48** (from 96 x 48), inside the alert panel's 120-wide
  slots; tile gaps, ring outset and column capacity unchanged.
- **7 characters a line** (from 8). An alert without `each` may wrap
  onto a second line at a space (`GRID` over `DIS`); an instance tile
  keeps its short on line 1 and the instance on line 2, 7 each. Longer is
  a load error. Config break: changelog note.
- `style: {severity_dots: false}` turns the dots off (beside `junctions`).
- Update CLAUDE.md's tile decisions (size, label length, CLR) and
  page-schema.md; snapshot tests per theme for dark, lit, escalatable,
  cleared, two-line and `+N` tiles.

**The annunciator band (settled 2026-12-12, with mocks on the E1003):**
band tiles share this look, 8 slots a row. The band sorts each system's
tiles (lit first, worst first; dark ones in `alerts.yaml` order), unlike
the alert panel's fixed order, and a long system wraps only into rows no
later system needs: past that, dark tiles give way and lit ones are
counted on `+N`. At 8 slots the house's HVAC system (8 alerts) had pushed
AQI out of its page's band. Band, panel and system tiles each keep a
`TileStyle`, so the band can go back to 96-wide tiles without dots in one
line. System tiles get no dots. A `+N` tile reads CLR only when every
alert it counts at its severity has cleared.

## 0.14 Simulation and demo

A clean way to test an alert set and to show the system to someone.
Four PRs, in order; 0.14.0 ships the first (the house waits on it), the
rest ship as 0.14.x.

1. **House items (0.14.0, released 2026-12-13)**
   - **Per-instance `severity` and `for:`** in `each:` (merging alerts
     shouldn't force one severity on every device). An instance's value
     replaces the alert's; `severity` on an instance of an alert with
     `levels` is a load error.
   - **Placeholders**: a `placeholders:` list in `defs.yaml` (one place per
     entity, not a flag on each use); `check --states/--ha` doesn't fail on
     them, `check --placeholders` lists them, and `check` warns about one
     used nowhere or one that now exists.
   - **`mfdhome alerts CONFIG`**: the alert catalogue as a Markdown table,
     by system in plate order, one row per alert (a parameterized one
     lists its instances; its condition shows `{entity}` where each
     fills one): system, id, severity, tile, hold, condition. So a house
     doesn't keep a copy.
2. **`mfdhome simulate CONFIG SCENARIO`** (0.14.1, released 2026-12-13): runs a scenario through the
   runtime on a simulated clock (a 30 s tick, as the server) and prints each
   change (raise, escalate, clear, acknowledge, connection) and what the
   banner names. Scenario steps gain `ack:` (`banner`, `all` or ids;
   `by:`) and `caption:`; a top-level `expect:` makes it a test (`lit:`
   exactly these, `includes:` at least these, `banner:`), exiting 1 on a
   miss. One pass (no loop), until the last step or expectation plus the
   config's longest hold or escalation, or `--until`. The example
   scenarios gain expectations and run as tests.
3. **Demo** (0.14.1, released 2026-12-13), run in a browser on the presenter's laptop:
   - `serve --scenario … --speed N`: the scenario's clock drives alerts,
     the tick and settling; `ack:` steps acknowledge live; `advance: 1h`
     moves the clock on, so holds and escalation show at once. Starting
     states' report times are dropped (a house dump doesn't go stale).
   - Captions: a strip across the top of the page, over it (the bottom
     strip holds the banner and keys).
   - **Demo page** (`/demo`): a scenario's `actions:` as buttons (steps
     timed from the press) plus RESET, beside every display (iframes of
     their live pages). `serve --demo`: the example house with three
     narrated stories (grid outage to a critical battery, a leak, one
     network fault, one alert) and GRID LOSS, SENSOR BATTERY DIES, DOOR
     LEFT OPEN. The standalone image ships `examples/`. Dropped from the
     plan: stories playing on their own in a loop (buttons instead).
   - `serve --freeze`: a scenario from Home Assistant's states now (the
     real house, frozen). `mfdhome relay HOST`: forward port 8099 to the
     add-on over a VPN, so a panel away from home shows the house live.
   - Only the add-on fires `mfdhome_alert` events (`serve --events`), so a
     second server against the same Home Assistant never notifies twice.
   - Taking the panel along (docs, `running.md`): hotspot or venue Wi-Fi,
     `server` overridden at flash time, then `--demo`, `relay` or
     `--freeze`.
4. **`mfdhome record CONFIG SCENARIO`** (0.14.3, released 2026-12-13): renders each display at
   each change to PNG frames and an animated GIF (1 s per scenario minute,
   2.5-5 s a frame; browser displays in full color, panels in their
   palette), to share without a server. Flashing cues show steady.
   `--action` plays a demo button (a story) on `simulate` and `record`.

## 0.15 Customization

- **User-defined glyphs** (done, 2026-12-15): `glyphs:` in `defs.yaml`
  (house-wide only), used by name as a `type`. Rect, circle, line, path and
  text in the glyph's own box (canvas units, not a unit box); ports on its
  edges; `state` plus declared numeric channels; `active` states fill
  `fill: active` shapes and `when` limits a shape to states (no general
  state-to-look map). The theme applies colors, weights and no-data dots.
  No `mirror` on glyphs yet. Glyphs don't contain other glyphs.
- **`mirror: true` on every asymmetric symbol** (done, 2026-12-14):
  two-terminal symbols reverse along their conductor (bottom to top when
  vertical), glyph and all; `water_heater`, `tank`, `router` swap sides;
  text stays upright; the outlet's `facing: left` became `mirror: true`.
  Audit: `battery`, `load_panel`, `appliance`, `ev_charger` have matching
  sides and don't take it.
- **Per-element port offsets** (done, 2026-12-15): `ports: {left: {offset:
  12}}` on a symbol or group slides an edge or named port along its edge,
  in canvas axes; checked at load to stay on the box (a return dropping
  from a floor group needs no `via` jog).
## 0.16 Simpler config (released 2026-12-17)

Goal: a dedicated person, comfortable with YAML and Home Assistant, writes
a house config by hand from the docs alone. Later in 1.x a GUI builds it,
so the format should also be easy for a program to read and write.

1. **Audit** (first PR, docs only; `docs/config-audit.md`, 2026-12-16): every key in `defs.yaml`,
   `alerts.yaml`, `displays.yaml` and pages, checked against the starter,
   example and a real house config. For each: keep, rename, merge, give a
   default or remove, with the break it costs. Tests for hand-writability:
   - one way to say each thing (shorthands only where they cover the
     common case, not as a second syntax);
   - defaults cover the common case, so a typical element is one line;
   - names say what they do, the same word for the same idea everywhere;
   - little repetition across elements, instances and pages;
   - every load error names the fix.
2. **Changes**, in PRs grouped by file, each with its config breaks in the
   changelog and an entry in the upgrade guide (`docs/upgrading.md`, new).
   The house config moves with each release.

### 0.16.2 Blower from a condition

A `furnace` or `air_handler` fills its fan on `blowing` states of `action`,
so in heat the fan lights with the burner. A house that models its blower
with a held condition (0.16.1) shows ducts that wait 30 s and run on 120 s
while the fan in the cabinet does neither (house report, 2026-12-18).

```yaml
- id: furnace
  type: furnace
  bind:
    action: {entity: climate.main, attribute: hvac_action}
    blower: {when: [heat_blower]}     # or an entity: binary_sensor.blower_running
```

- **A binding from a condition**: `{when: [...]}` or `{any: [...]}` (as in
  `flow:`) reads `on` while the condition holds and `off` otherwise; no
  data when the condition can't be judged. Any channel takes it; held
  conditions read as shown.
- **`blower` channel** on `furnace` and `air_handler`, optional: when
  bound, the fan fills while it reads one of `blower_on` (default `[on,
  true, running]`) and `blowing` is ignored; unbound, as today. An entity
  binding is the same channel, so a current clamp or airflow switch
  replaces the condition without touching the page.
- Docs (page-schema.md: Symbols table, HVAC, Held conditions), changelog;
  tests: render with the fan off while heating and the blower condition
  false, and on after the burner stops while it holds.

## 0.17 Style

Moved from 0.15 (2026-12-15), after the config pass so its keys follow it.

- **Layout and colors from the config** (done, 2026-12-18): `style:` in
  `defs.yaml` (defaults unchanged): `tiles` (panel, band and system
  tiles' width, dots and CLR mark; `chars`; `gap`), `keys` (width, which
  system plates follow; height, the bottom strip and banner), and
  `themes` (each built-in theme's role colors and background). Checked at
  load (labels fit, rings apart, plates fit, roles distinct, panel
  palettes); `check` warns about elements in the strip and a squeezed
  banner. `severity_dots` became per-tile `dots` (a break). Label scales
  and the hatch angle stay constants until a house asks (decided
  2026-12-18: no layout effect, no request).

## 0.18 Docs and examples

A pass over every doc (`README.md`, `docs/`, `addon/DOCS.md`, `CLAUDE.md`)
and example (`examples/`): shorter sentences, no repeated explanations, one
place per fact, release notes for 0.12-0.15 folded into the reference. The
starter config stays the smallest working house.

## 1.0 Release

The upgrade guide complete, and a friend's install tested from scratch with
the starter config.

## Later

- **Config builder (1.x):** a GUI app that builds a house config, written
  as the same YAML a person would write.
- A rate from a running total for display-only counters (a counter an alert
  uses gets a Home Assistant helper).
- CLAUDE.md "Future work" items stay unscheduled.
