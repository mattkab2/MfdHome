# Page definition format

Pages are YAML files. A config directory looks like this:

```
config/
  defs.yaml        # optional: shared thresholds, named conditions, staleness
  alerts.yaml      # optional: systems and alerts (see "Alerts" below)
  displays.yaml    # optional: physical displays (see "Displays" below)
  pages/
    electrical.yaml
    water.yaml
```

Files are parsed as YAML 1.2, so bare `on`, `off`, `yes` and `no` are strings,
not booleans. Unknown keys are errors, naming the closest known key. Every
problem is reported with its file, line and location, for example:

```
pages/electrical.yaml:23: elements[3].bind.voltage: unknown breaker channel 'voltage'; expected: state
```

`examples/starter/` is a minimal config to copy ([new-house.md](new-house.md));
`examples/config/` a complete example house.

## Page

```yaml
# pages/electrical.yaml: the page id is the file name (electrical)
title: ELEC                  # drawn top left
canvas: {width: 1000, height: 600}   # optional (this is the default): logical units
annunciator: [GRID, BATT]    # optional: systems in the band on taller displays
defs: {...}                  # optional page-local defs (same shape as defs.yaml)
elements: [...]
```

The page draws its `title` centered on (80, 40), so no element may take the
id `title`. The canvas is in logical units, scaled to each display. Page-local
`defs` may not redefine a name from the shared `defs.yaml`.
`annunciator` names the systems this page is about, most relevant first: on
a taller display their alerts fill the band below the page (see "Taller
displays").

## Elements

Every element has an `id` (unique on the page) and a `type`: a symbol type
(below), `line`, `node`, `text`, `tile`, `group`, `enclosure`,
`alert_log`, `alert_panel`, or a floorplan `room` or `wall`.

### Symbols

Any registered symbol type, or a glyph the house defines (see "Glyphs"), centered at `at`:

```yaml
- id: battery
  type: battery
  at: [200, 300]
  orientation: horizontal    # or vertical; default horizontal
  name: BATT                 # or {text, anchor, offset}
  bind:
    level: sensor.battery_soc                     # shorthand
    power: {entity: sensor.battery, attribute: power}   # long form
  status: {...}
  readouts: [...]
  params: {...}              # type-specific settings
  ports: {left: {offset: 12}}  # optional: slide a port along its edge (see Ports)
```

| Type | Channels (primary first) | Required | Params |
|---|---|---|---|
| `battery` | `level` (numeric, sets fill), `power` (numeric) | `level` | none |
| `breaker` | `state` | `state` | `closed`: states that mean closed, default `[on, closed]` |
| `solar_panel` | `power` (numeric) | `power` | none |
| `transfer_switch` | `state` | `state` | `connected`: states that mean grid-connected, default `[on, connected, grid, closed]` |
| `load_panel` | `power` (numeric) | none | none; ports `l1`-`l4` and `r1`-`r4` at its breakers |
| `electric_meter` | `power` (numeric), `energy` (numeric) | none | `label`: up to 5 characters drawn inside, default `kWh` |
| `water_meter` | `flow` (numeric), `total` (numeric) | none | `label`, default `GAL` |
| `smart_breaker` | `state`, `power` (numeric) | `state` | `closed`, as for `breaker` |
| `ball_valve` | `state`, `position` (numeric) | `state` | `open`: states that mean open, default `[open, on]`; `moving`: default `[opening, closing]`; `actuated`: true for a motorized or solenoid valve |
| `globe_valve` | `state`, `position` (numeric) | `state` | as for `ball_valve` |
| `check_valve` | `state` | none | none |
| `backflow_preventer` | `state` | none | none |
| `prv` | `pressure` (numeric) | none | none |
| `gas_meter` | `flow` (numeric), `total` (numeric) | none | `label`, default `CCF` |
| `tank` | `state` | none | `tag`: up to 4 characters (`SOFT`, `FILT`, `EXP`); `connections`: `top` (default), `sides` or `bottom` |
| `pump` | `state`, `power` (numeric) | none | `running`: states that mean running, default `[on, running]` |
| `water_heater` | `temperature` (numeric), `heating` | none | `heating`: states that mean the burner is lit, default `[on, heating]` |
| `outlet` | `state` | none | `label`: up to 5 characters, default `OUT`; `outdoor`: true doubles the back edge; `inlets`: 1 (default) or 2 for hot and cold; `mirror` |
| `sensor` | `state` | none | `code`: up to 3 characters drawn inside (`W`, `S`, `CO`, ...); `active`: states that mean tripped, default `[on]` |
| `gauge` | `value` (numeric) | `value` | `format`: a named format or format string, default `auto` (a binding's `unit` replaces the entity's) |
| `radon` | `value` (numeric) | `value` | as for `gauge`; `format` defaults to `"{:.1f} pCi/L"` |
| `furnace` | `action`, `blower` | none | `coil`: true adds an AC coil; `heating`: actions that light the burner, default `[heating, on]`; `cooling`: actions that chill the coil, default `[cooling]`; `blowing`: actions that run the blower, default `[heating, cooling, fan, on]`; `blower_on`: `blower` states that run it, default `[on, true, running]` (when `blower` is bound, `blowing` is ignored); `mirror` (return on the right, refrigerant and gas on the left) |
| `air_handler` | `action` | none | as for `furnace` (no burner); `coil` defaults to true; `mirror` likewise |
| `condenser` | `action`, `power` (numeric) | none | `running`: actions that run the compressor, default `[cooling, on]`; `mirror` (`refrigerant` on the right) |
| `humidifier` | `action`, `humidity` (numeric), `setpoint` (numeric), `panel` (numeric: the water panel's life, %) | none | `humidifying`: actions that fill the drop, default `[humidifying, on]`; ports `in` (left), `out` (right), `water` (bottom); `mirror` |
| `generator` | `state`, `power` (numeric), `fuel` (numeric) | none | `running`: default `[on, running, exercising]`; port `out` (right, or bottom when vertical) |
| `ev_charger` | `state`, `power` (numeric) | none | `plugged`: states with a car plugged in (cable drawn), default `[on, connected, plugged, plugged_in, preparing, suspended_ev, suspendedev, suspended_evse, suspendedevse, finishing, charging]`; `charging`: states that fill the plug, default `[charging]`; port `in` (top) |
| `appliance` | `state`, `power` (numeric) | none | `code`: up to 3 characters (`WSH`, `DRY`, `DW`); `running`: default `[on, running]`; or `threshold`: running while `state` reads above it (bind `state` to a power sensor) |
| `damper` | `state`, `position` (numeric) | `state` | as for `ball_valve` (`open`, `moving`, `actuated`) |
| `thermostat` | `temperature` (numeric), `setpoint` (numeric), `action` | `temperature` | `format`: for both temperatures, default `{:.0f}°` |
| `opening` | `state` | none | `kind`: `door` (default), `window` or `overhead`; `length` (default 36); `swing`: `up`/`left` or `down`/`right`; `hinge`: `start` or `end`; `angle`: degrees, for a diagonal wall; `open`: states that mean open, default `[on, open]` |
| `stairs` | none | none | `length` along the run (default 100); `width` (default 30); `treads` (default one per 10); `up`: `end` (default) or `start` |
| `alarm_panel` | `state` | `state` | none |
| `combiner` | `power` (numeric) | none | `inputs`: number of branch circuits, 1 to 4, default 2 |
| `router` | `state`, `cpu`, `memory`, `temperature` (numeric) | none | `lan`: LAN port numbers to break out, ports `lan<n>` down its right edge; `wan`: the WAN port's number, port `wan` on its left edge; `mirror` |
| `network_switch` | as for `router` | none | none |
| `access_point` | as for `router`, plus `clients` (numeric) | none | none |
| `host` | as for `router` | none | none |
| `radio` | `state`, `rssi`, `snr`, `noise_floor`, `hops`, `battery` (numeric) | none | none |

**`mirror: true`** reverses a symbol whose sides differ. A two-terminal
symbol (`breaker`, `smart_breaker`, `transfer_switch`, `combiner`, the
meters, valves and inline fittings, `damper`, `pump`, `generator`) then
runs right to left, or bottom to top when vertical: its ports swap ends and
its glyph turns with them (a check valve's or pump's arrow, a valve's inlet
triangle while it moves, a combiner's fuses). The `water_heater`, `tank`,
`router`, `outlet` and HVAC cabinets swap left and right whatever their
orientation. Text stays upright: a meter's unit, a tank's tag and a router's
port numbers are drawn as usual, the numbers beside their moved sockets.
Symbols whose sides match (a `battery`, a `load_panel`, a `sensor`) don't
take it.

A `load_panel` has a port at each breaker it draws (`l1` to `l4` down the
left side, `r1` to `r4` down the right), so a circuit can leave from its own
breaker.

A `router` can break out its LAN ports: `params: {lan: [1, 2, 3, 4, 6, 7]}`
lists them top to bottom down its right edge, each a numbered square with a
port (`gateway.lan3`), and the router grows taller to fit. `wan: 5` adds the
WAN port the same way, centered on its left edge (port `gateway.wan`). Each device on the
gateway then gets its own line instead of sharing a junction; give unused
ports a place in the list and simply leave them unconnected.

`transfer_switch` is a grid-isolating ATS, as used in whole-home battery
backup. Its grid contact faces left (top when vertical) and its load contact
right (bottom). The blade is closed to the grid when connected and swung open
when islanded.

Meters are a circle with their unit inside, read upright in either
orientation. Their `in` and `out` ports are on the left and right (top and
bottom when vertical). A meter's power follows the grid convention: negative
means export.

A `smart_breaker` is a remotely switched breaker, such as a battery system's
smart circuit: the breaker symbol plus a small actuator box below the
contact. Displays only show its state; they don't switch it.

A `combiner` joins branch circuits (such as microinverter strings) onto one
output. Each input runs through a small breaker mark to a bus bar. Its ports
are `in1` to `inN` spaced evenly down the left edge (across the top when
vertical, `in1` on the right) and `out` on the right (bottom).

Valves follow the P&ID convention: two triangles tip to tip, outlined when
open and filled when closed. While opening or closing, only the inlet
triangle is filled. Any state that isn't `open` or `moving` counts as closed.
A ball valve has a hollow circle at the tips, a globe valve a solid dot.
`in` is on the left (top when vertical) and `out` on the right (bottom).
`position` is for readouts, such as a percentage open. `actuated: true` adds
the actuator mark above the body (a smart shutoff, an irrigation zone), as on
a smart breaker; the element's box grows to include it, so labels stay clear.

Inline fittings are self-acting, so they need no binding: a `check_valve` (a
triangle pointing downstream with a seat bar), a `backflow_preventer` (two
checks in series in a box) and a `prv`, a pressure reducing valve (a valve
body with a spring dome above; bind `pressure` to show the downstream
pressure). All run `in` to `out`, left to right or top to bottom.

A `tank` is a vessel such as a water softener, filter or expansion tank,
tagged inside. Its `connections` are `in` and `out` on top (`top`, the
default), `in` on the left and `out` on the right (`sides`, an inline
filter), or a single `port` underneath (`bottom`, an expansion tank). A
`pump` (a circle with a triangle pointing downstream, filled while running)
runs `in` to `out`. A `gas_meter` is the meter circle labelled `CCF`.

A `water_heater` is a gas tank heater: a tall rounded tank with a burner
flame at its base, drawn solid while `heating` and outlined otherwise. Its
ports are `cold` (top, left of center), `hot` (top, right) and `gas` (left
side, by the burner). Home Assistant water heaters report temperature as an
attribute: `temperature: {entity: water_heater.tank, attribute: current_temperature}`.

An `outlet` is a point of use (a sink, a hose bib), drawn the P&ID way: a
terminal flag with a short tag inside (`label: SINK`, `HB`, ...), its flat
back flush with the pipe that feeds it through `in`. `outdoor: true` doubles
that back edge, the wall the pipe passes through. `inlets: 2` (a sink) swaps
`in` for `cold` (upper) and `hot` (lower) on the back, so a water heater's
cold inlet and hot outlet reach it without the pipes crossing. Outlets are
always horizontal, fed from the left with the flag pointing right;
`mirror: true` turns one to be fed from the right (0.15; `facing: left`
before). Outlets also end lines that
leave the page's subject, such as a circuit to an outdoor condenser. No
binding is needed; `state` is there for status rules (the line feeding the
outlet shows whether water flows).

Network devices are abstract boxes told apart by a mark inside or above:
a `router` (a gateway) has a circle crossed by four routes, a
`network_switch` a row of ports, an `access_point` Wi-Fi arcs rising from a
flat body, a `host` (a server, such as the one running Home Assistant)
stacked drive bays, and a `radio` (a LoRa node, such as a MeshCore companion
or repeater) an antenna mast topped by the schematic antenna, an inverted
triangle. They draw nothing from their state: bind `state` (a UniFi device
state, a node's online sensor) for status rules, usually a named map, and
the numeric channels for readouts. `hops` is how many repeaters a radio's
messages pass through (0: heard directly). Only the outline takes the status
weight; the marks inside keep theirs, so they stay legible on e-paper. The
access point's arcs and the radio's mast stand above the body, inside the
element's box, and their side ports are level with the body.

Point sensors come in three kinds. A `sensor` is an on/off detector (leak,
smoke, CO, gas, motion): a small diamond, so it can't be mistaken for a meter,
with a short code inside, drawn filled while tripped. A `gauge` shows a
reading (a room temperature, a pressure) inside a small box. A `radon`
readout (120 x 32) is the radiation trefoil in a square with the reading in a
box on its right, in pCi/L by default; Home Assistant reports radon in
Bq/m³, so convert on the binding (1 pCi/L = 37 Bq/m³). All take status
rules like any symbol, so a wet leak sensor can be a warning:

```yaml
- {id: leak_basement, type: sensor, at: [640, 520], params: {code: W},
   bind: {state: binary_sensor.leak_basement}, status: {map: {"on": warning}}}
- {id: pressure, type: gauge, at: [230, 310], params: {format: "{:.0f} psi"},
   bind: {value: sensor.water_pressure}}
- {id: radon, type: radon, at: [420, 250],
   bind: {value: {entity: sensor.radon_1day_average, scale: 0.027027}},
   status: {thresholds: {caution_high: 4, warning_high: 8}}}   # EPA: act at 4
```

The primary channel decides the "no data" display: if it is bound but has no
usable value (or a non-numeric value on a numeric channel), the element is
drawn gray and dotted.

A binding can correct an entity's numbers as they're read:

```yaml
bind:
  rate: {entity: sensor.grid_power, scale: -1}           # inverter reports export as positive
  power: {entity: sensor.battery_kw, scale: 1000, unit: W}  # kW sensor shown in W
```

`scale` multiplies numeric values; non-numeric states pass through unchanged.
`unit` replaces the entity's own unit after scaling. Status rules, flow arrows
and readouts all see the corrected value.

A binding (or a condition) can read a value from Home Assistant's statistics
instead of the entity's state:

```yaml
bind:
  value: {entity: sensor.gas_meter_reading, stat: change, window: today}   # used today
```

- `stat`: `change` (a total's use over the window), `mean`, `min` or `max`.
- `window`: `today`, `week` or `month` (calendar, in Home Assistant's time
  zone), or a rolling duration (`24h`, `7d`).
- The server fetches each one the config uses at start, every 5 minutes, and
  within 30 s of a config reload, in the entity's unit. It is unavailable
  until fetched, and for an entity Home Assistant keeps no statistics for
  (no `state_class`; `check` names those). No `attribute` with `stat`.
- `mfdhome dump-states --config DIR` stores them in the dump, so `render` and
  `check` work offline.

A channel can also bind to a condition, `{when: [...]}` or `{any: [...]}`,
written as anywhere else: it reads `on` while the condition holds and `off`
otherwise, and has no data when every value the condition reads is missing.
For something with nothing to measure it by, such as a furnace's blower
following a held condition (see "Held conditions"); the condition reads
entities only (no `channel:`):

```yaml
bind:
  action: {entity: climate.main, attribute: hvac_action}
  blower: {when: [heat_blower]}      # later: binary_sensor.blower_running
```

A channel can also bind to another element's channel by naming it
`element.channel`, for example `rate: array.power` (a group's derived sum).
The part before the last dot must be a top-level symbol or group on the page.
Chains aren't allowed: the target channel can't itself be bound to an element.

### Lines

```yaml
- id: grid
  type: line
  from: [880, 300]           # a coordinate, a node id, or element.port
  to: main_breaker.out
  via: [[700, 250]]          # optional bend points (otherwise auto-routed)
  draw: plain                # optional: cased (default) | plain | wavy
  tag: HW                    # optional: what it carries, or {text: HW, along: 0.7}
  bind: {rate: sensor.grid_power}
  flow: {threshold: 10}      # or just 'true' (threshold 0: any nonzero rate), or a condition
  name: {text: GRID, along: 0, anchor: right}
  status: {...}
  readouts: [rate]
```

A line always runs `from` one endpoint `to` another. Give `via` points for an
exact polyline; endpoints can be plain coordinates.

`draw` sets how the line is drawn:

| `draw` | Drawn as | For |
|---|---|---|
| `cased` (default) | a hollow pipe; cased lines merge cleanly where they meet | lines that carry something: power, water, air, data |
| `plain` | a single stroke | sensing and minor connections |
| `wavy` | a single stroke along a sine wave across the route | links through the air (radio) |

A wavy line fits a whole number of half-waves between bends, so it crosses
its route at every bend, and runs straight into its ports. The wave is the
same size on every theme. Widths come from the theme, so every pipe on a
page is the same width; color and pattern can't be set, because they carry
the line's status. (`casing: false`, from before 0.3.0, is now `draw: plain`.)

A `tag` (up to 4 characters: `CW`, `HW`, `GAS`, `SA`, `RA`) names what the
line carries, the way a P&ID labels its lines, since color can't: it's
reserved for status. It's drawn as a small plate on the line, a quarter of
the way along unless `along` says otherwise, in the line's status color.

#### Routing

A `from`/`to` line without `via` is routed automatically with at most one
elbow:
- **Aligned endpoints:** a straight line.
- **Otherwise:** one right-angle bend. The first leg leaves along the start
  port's outward direction; a `right` port goes horizontal first. If the start
  has no direction (a node or a coordinate), the last leg enters the end port
  head-on. If neither end has a direction, it goes horizontal first.

For another path, such as the other leg first, give the bends with `via`;
the segments between its points may be diagonal. Status patterns, flow
arrows and tags follow a line at any angle.

Lines have three channels. `rate` (numeric, primary) is whatever the line carries,
such as power in W, water flow in gal/min or throughput in Mbps. With `flow`,
an arrow is drawn when `|rate| > threshold` (default 0, so any nonzero rate;
set a threshold for noisy sensors, such as power hovering around zero):
positive flows from the first point toward the last, negative flows backward
(e.g. grid export). A flowing
line with normal status is drawn in the active color (Gruvbox blue).

Where there's nothing to measure (an air duct, a gas line, an irrigation
pipe), flow can come from a condition instead, written like a status rule's
`when` or `any`: the line flows from its first point toward its last while
the condition holds. `reverse: true` flips the direction (for a rate too).
There's no rate, so there's nothing to read out.

```yaml
- id: supply_1
  type: line
  from: furnace.supply
  to: trunk
  flow:
    when: [{entity: climate.main, attribute: hvac_action, in: [heating, cooling, fan]}]
```

A line that physically can't carry anything at times (a feeder whose relay
is open) can gate flow from its rate with `while`, written like `when`: no
flow while it fails, whatever the rate reads. The rate still sets direction
and readouts. This matters on averaging displays, where a reading taken just
before a grid outage can keep the 5-minute average above the threshold after
the relay has opened. The condition is judged on live states.

```yaml
- id: grid
  type: line
  bind: {rate: sensor.grid_power}
  flow:
    threshold: 10
    while: [{entity: binary_sensor.grid_connected, eq: "on"}]
```

`rate_back` (numeric) makes a line two-way, for links that report each
direction separately: a network port's download and upload, or a grid feed's
import and export as two positive sensors. Each rate is then a magnitude in
its own direction (`rate` from the first point toward the last, `rate_back`
the other way), with its own harpoon: the forward one on the side of the
line's first `rate` readout (by default above horizontal lines, right of
vertical ones), the backward one on the other side. Readouts of `rate_back`
default to that other side, and a two-way line's labels sit clear of both
harpoons. The core is solid while either direction flows; the `threshold`
applies to both, and `reverse` swaps them. A condition can't drive a two-way
line.

```yaml
- id: to_core
  type: line
  from: lan
  to: core_switch.left
  bind: {rate: sensor.core_switch_port_1_rx, rate_back: sensor.core_switch_port_1_tx}
  flow: {threshold: 1}
  readouts:
    - rate                   # above, over the download harpoon
    - rate_back              # below, under the upload harpoon
```

`state` is the link's own state, for a line whose health can be read but
not measured, such as a radio link's reachability or the device at the far
end of a cable. A line with only `state` bound takes it as its primary
channel, so `map` reads it and a link with no data is drawn gray and dotted.
Beside a `rate`, give `from: state` to map it:

```yaml
- id: rf
  type: line
  from: radio.right
  to: repeater.left
  draw: wavy
  bind: {state: binary_sensor.repeater_online}
  status: {map: {"on": normal, "off": caution}}
```

The arrow is a harpoon (⇀) beside the line: a shaft parallel to it, set off
from its edge, with a half-arrowhead flaring away from the line at the
downstream end. It never covers the line's core, so the status patterns
always show in full. It sits level with the line's first readout, on the
other side of the line (below horizontal lines and left of vertical ones for
default readout positions), sliding along the leg if needed so it never wraps
a bend. A line without readouts gets it in the other half from its tag, or
at the middle of its longest leg.

Where the harpoon adds nothing (a short run between two pieces of
equipment) or would sit under a group's frame, `arrow` in `flow` drops or
places it. The solid core still shows flow, and readouts keep their places:

```yaml
flow: {when: [main_running], arrow: false}          # no harpoon (both, on a two-way line)
flow: {when: [main_running], arrow: {along: 0.8}}   # centered at 0.8 of the line's length
```

`along` slides along the leg like the default placement. `mfdhome check`
warns about a harpoon that falls under the frame of a group drawn over the
lines.

#### Ports

An endpoint `element.port` attaches the line to an element:

- Every symbol, tile and group has edge and corner ports named like anchors:
  `top`, `bottom`, `left`, `right` and the corners (`top-left`, and so on).
  Edge midpoints sit on the element's own axis.
- Edge ports have an outward direction, which routing follows. Corners and
  nodes have none.
- Breakers add `in` and `out`, and transfer switches `grid` and `load`. Both
  follow the symbol's orientation.
- Other types add the named ports described with them above: `in`/`out`
  on meters, valves, fittings, tanks and pumps, and ports on combiners, load
  panels, outlets, water heaters, HVAC cabinets, condensers and
  humidifiers, generators, EV chargers, and routers.
- Nodes take no port: `to: bus`.
- Items inside a group can't be connected to; use the group's ports.

A symbol or group can move where its lines attach without changing the
symbol: `ports` slides a port along its edge by `offset`, in canvas units
(positive is right along a top or bottom edge, down along a left or right
one, on a mirrored symbol too):

```yaml
- id: floor_2
  type: group
  ports: {bottom: {offset: 40}}    # the return drops 40 right of the middle
  ...
- {id: ra_2, type: line, from: floor_2.bottom, to: ra_riser}
```

- Any edge midpoint (`left`, `top`, ...) or named port with a direction
  (`in`, `lan3`, `gas`) can be offset; corners can't. A named port slides
  across its direction: `in` on a horizontal valve moves up or down.
- The port must stay on the element's box: `check` names the range allowed.
- Every line on that port uses the moved point, and routing still follows
  its direction. Items inside a group take no `ports`.

Endpoints resolve when the page loads, so a line can refer to elements defined
later in the file.

#### Severity patterns

A line shows its status by pattern as well as color, so it reads on displays
without color:

| Status | Pattern |
|---|---|
| normal, no flow | solid walls, blank (hollow) core |
| normal, flowing | **solid core** in the status color while \|rate\| is above the flow threshold |
| caution | solid walls, **dashed core**, flowing or not (the arrow shows flow); long dashes if uncased, so they never read as dots |
| warning | hatched: stripes fill the hollow, rotated to cross each segment; casing is forced on (a wavy line becomes a wavy pipe) |
| unavailable | dotted: a cased line's walls become two rows of square dots (one on every corner and end), an uncased line a row of round dots |

On a wavy line the patterns follow the wave.

### Nodes

A connection point that isn't equipment, such as a bus junction:

```yaml
- {id: bus, type: node, at: [500, 300]}
```

When three or more lines attach to a node, a junction dot is drawn on top of
them. When every line meeting there has no data, the dot is a ring in the
no-data color instead. `style: {junctions: none}` in `defs.yaml` (see
"Defs") turns the dots off house-wide.

Pipes join cleanly with or without a dot: every line's walls are drawn
first, then every line's hollow, then cores, so no wall end crosses an open
pipe and an idle pipe never cuts into a flowing one. A core runs on to the
node's center, so cores meeting at a corner leave no notch.

### Text

```yaml
- {id: floor_label, type: text, at: [254, 420], text: 1ST FLOOR, align: middle}   # start | middle | end
```

### Tiles

A system tile shows one system from `alerts.yaml` (the worst of its alerts;
the alert panel shows them one by one). Tiles have a fixed size (108 x 48)
and are centered at `at`. A label has up to 7 characters a line; a longer
one wraps at a space onto a second line (`GRID TIE` reads `GRID` over
`TIE`), and one that still doesn't fit is a load error:

```yaml
- {id: grid_tile, type: tile, at: [224, 232], system: GRID, label: GRID TIE}   # label optional
```

For a row or block of tiles, use a frameless, unpadded group of them (see
Groups). A tile item's id defaults to its system, so the ids below are
`annunciator.GRID` and so on:

```yaml
- id: annunciator
  type: group
  at: [144, 200]
  frame: none
  padding: 0
  grid: {columns: 4, gap: 24}
  item_defaults: {type: tile}
  items: [{system: GRID}, {system: BATT}, {system: WATER}, {system: LEAK}]
```

What a tile shows:

| State | Appearance |
|---|---|
| Dark | Nothing lit. |
| Lit | The worst active or latched severity in the system. Advisories light in the active color. |
| CLR | Every lit alert at that severity has cleared but is unacknowledged: CLR reads up the tile's right side. |
| Attention cue | Shown while a caution or warning is unacknowledged: flash, pulse or ring, depending on the theme and the display's `attention`. |
| Unavailable | Dotted: every entity the system's alerts read has no data. |

### Alert log

The alert history, newest first, in a box (`at` is its top-left corner):

```yaml
- id: log
  type: alert_log
  at: [40, 56]
  size: [920, 480]
  systems: [GRID, BATT]      # optional: only these systems (default: all)
```

- **One row per change:** each raise, clear and acknowledgement of a caution
  or warning (RAISED, CLEARED, ACK and the display that acknowledged);
  advisories read START and END. An alert that stays raised adds nothing
  until it changes.
- **Flapping:** an alert raised again within 5 minutes of clearing folds into
  one FLAPPING xN row with its first raise time, until it stays clear or is
  acknowledged. A `for:` hold time on the alert stops most flapping at the
  source.
- **Batches:** a thin rule separates events more than a minute apart, so
  alerts raised together read as one block.
- **Home Assistant outages** show as CONNECTION LOST and RESTORED rows (only
  in logs without `systems`). Alerts are frozen while disconnected.
- **Logged state changes** (see "Logged state changes" below) appear as
  information rows under their system, such as the alarm panel arming.
- **Paging:** rows that don't fit go on further pages. On a page with a log
  the middle keys are PG UP (older) and PG DN (newer); the header shows which
  rows are on screen. The log always reopens on its newest entries.
- Times are in the server's local time; the date shows where the day changes.

List the log page last in a display's `pages`: the home (alerts) page comes
first, so PREV from it lands on the log.

### Alert panel

Every alert as a tile, in columns of systems (the alerts page). Each system's
tiles are framed, with its plate (a soft-key-sized plate naming the system,
in the theme's plate color) on the frame's top line; systems stack down a
column while they fit. `at` is the box's top-left corner:

```yaml
- id: alerts
  type: alert_panel
  at: [30, 54]
  size: [940, 502]             # six columns of 140-wide frames, 20 apart
  systems: [FIRE, GAS, SEC]    # optional: these, in this order (default: all)
```

- A tile is dark while its alert is inactive (dotted when nothing the alert
  reads has data), and lit, cleared (CLR) and cued like a system tile
  otherwise. Plates carry no status.
- **Severity dots** down an alert tile's left side say how bad it can get:
  one dot for each severity it can show (its levels, or its severity, and
  one step above its lowest with `escalate`), each in its slot: advisory
  at the bottom, caution in the middle, warning at the top. A warning-only
  alert (LEAK) has one dot, at the top; a caution that escalates (BATT LO)
  has two, middle and top. Lit, the dots up to the severity shown are
  filled, so a hollow dot above them means room to escalate. Dark, they're
  drawn in the dim color. A `+N` tile has the dots of every tile it counts,
  filled to the worst.
  `style: {tiles: {panel: {dots: false}}}` in `defs.yaml` turns them off
  (`band` likewise; see "Style"). System tiles have none.
- Tiles here keep the order of `alerts.yaml`, lit or not (the band sorts
  them; see "Taller displays").
- A group is 46 units tall plus 64 per tile. On a display taller than the
  page, the box reaches down to the bottom strip.
- **When tiles don't fit** a column, dark tiles give way first, from the
  end; lit tiles are never dropped: the last slot counts the rest (`+2`),
  lit like the worst of them.

### HVAC

An `air_handler` is a cabinet with an AC evaporator coil on top and its
blower (a fan); a `furnace` is one with a gas burner (a flame) at the bottom,
and a coil only with `coil: true`. Bind `action` to the thermostat's
`hvac_action` attribute: the coil is filled while cooling, the fan while the
blower runs and the flame while heating. A blower that lags the burner (a
furnace's fixed delays) binds `blower` too, to a sensor or a held condition,
so the fan follows it rather than `action`; bound with no data, the fan
isn't shown running. Ports: `supply` (top), `return`
(left, at the blower), `refrigerant` (right, at the coil) and `gas` (right,
at the burner), each only where the cabinet has that section; `mirror: true`
swaps left and right, for a system on the left of a page with its condenser
and gas outside it. A `condenser` is the outdoor AC unit, its fan seen from
above, filled while the compressor runs; its `refrigerant` port (left, or
right with `mirror: true`) faces the air handler (a plain line tagged
`REF`). Bind `power` to the condenser's measured draw (a smart circuit, say)
to show it as a readout. A `damper` is a blade on a
pivot in a duct: along the flow when open, across it when closed, diagonal
while moving; `actuated: true` marks a motorized zone damper. A `thermostat`
shows the room temperature, the setpoint and what it's doing (HEAT, IDLE,
FAN, ...), in the active color while equipment runs:

```yaml
- id: upstairs
  type: thermostat
  at: [920, 110]
  bind:
    temperature: {entity: climate.upstairs, attribute: current_temperature}
    setpoint: {entity: climate.upstairs, attribute: temperature}
    action: {entity: climate.upstairs, attribute: hvac_action}
  status: {alerts: [upstairs_below_setpoint]}
```

Room temperatures fit in a group of gauges whose format carries the room
(`format: "BD1 {:.0f}°"`), so a floor reads as one framed panel that takes
its coldest room's caution. Ducts are lines tagged `SA` and `RA`.

### Equipment

One inner glyph each, filled while working: `generator` (circle with a sine
wave), `ev_charger` (upright box with a plug; a cable down from it while
plugged in), `humidifier` (box with a drop; inline in a duct, air `in` and
`out`, or beside one through either; a `CW` line from `water`; bind `panel`
to its water panel's remaining life and show it as a readout, like a
filter's), `appliance` (box with a control strip and a code; the whole box
fills). An appliance on a smart plug with no state
of its own runs on a power threshold:

```yaml
- id: dryer
  type: appliance
  at: [260, 420]
  params: {code: DRY, threshold: 10}       # W; not with `running`
  bind: {state: sensor.dryer_power, power: sensor.dryer_power}
  readouts: [power]
```

Faults come from `status` as on any symbol (`map: {error: caution}`).

### Floorplans

A floorplan page (a security page, say) is drawn from the same elements as
any other page, plus rooms and walls. Structure is drawn in the theme's
structure color so it recedes; only things that report take status colors.

```yaml
- {id: living, type: room, name: LIVING, points: [[80, 80], [420, 80], [420, 300], [80, 300]]}
- {id: exterior, type: wall, exterior: true, points: [[80, 80], [760, 80], [760, 520], [80, 520], [80, 80]]}
- id: front_door
  type: opening
  at: [80, 330]                      # the middle of the opening, on the wall
  orientation: vertical              # along the wall
  params: {kind: door, length: 44, swing: right}
  bind: {state: binary_sensor.front_door}
  status:
    caution: [{channel: state, eq: "on"}, armed]
- id: panel
  type: alarm_panel
  at: [880, 110]
  bind: {state: alarm_control_panel.house}
  status: {map: {triggered: warning, pending: caution, arming: caution}, default: normal}
```

- **`room`**: a polygon with a `name` (placed in the middle, or at
  `label_at`). Rooms have no channels; their `status` can use entity rules
  and alerts (for example a room with smoke), and then the outline takes the
  status color.
- **`wall`**: a static polyline; `exterior: true` draws it heavier.
- **`opening`**: a door or window in a wall, bound to a contact sensor. The
  wall is cut under it and its ends marked. A closed door is a leaf across
  the gap; an open one swings 90 degrees toward `swing` around its `hinge`
  end, with the swing arc. A closed window is a double line; an open one
  is a bare gap between brackets at its jambs. An `overhead` door (a garage door) is a panel
  across the gap; open, the gap is clear and the panel shows lifted overhead
  on the `swing` side, a box reaching into the room. On a
  diagonal wall, `angle` turns the opening (degrees, clockwise from pointing
  right; `orientation` is then ignored), and its sides turn with it: at 45
  the wall runs down-right and `down` is down-left of it. Its box includes
  the door's swing.
- **`stairs`**: a flight drawn as structure (never a status color): its
  outline, a line at each tread and an arrow pointing up the flight. It runs
  along its `orientation`; `up: start` points the arrow to the top (or left)
  end.
- **`alarm_panel`**: the panel's state in words (DISARMED, ARMED AWAY, ENTRY
  DELAY, TRIGGERED, ...), drawn in the active color while armed; status rules
  make it a caution or warning.
- Point sensors (motion `M`, smoke `S`, glass break `GB`, ...) are `sensor`
  symbols. Displays only show the system: they never arm, disarm or silence
  it.

### Groups

A group lays out items inside itself. Items have no positions or connections of
their own: they connect through the group, which has ports like a symbol.

```yaml
- id: array
  type: group
  at: [348, 30]                      # top-left of the group's box
  grid: {columns: 6, gap: 8}         # gap: [x, y], or one number for both
  padding: 12                        # frame to cells (default 12)
  frame: outline                     # or none
  over_lines: true                   # drawn above every line (default)
  name: {text: SOLAR, anchor: left}
  channels:                          # derived from the items
    power: {sum: power}              # sum | min | max of an item channel
    offline: {count: unavailable}    # count of items in a status
  status:
    caution: [{channel: offline, ge: 2}]
  readouts: [power]
  item_defaults: {type: solar_panel}  # merged into every item
  items:
    - {id: p1, bind: {power: sensor.pv_p1_power}}
    - {id: p2, bind: {power: sensor.pv_p2_power}}
```

- **Items** can be symbols, tiles or nested groups, and each one is listed
  explicitly. A group's own `ports` (offsets) work as on a symbol (see
  Ports). Item ids are scoped to the group, so `p1` becomes `array.p1`. An
  item can't set `at`.
- **Grid:** items fill `columns` cells a row, in order. Cells are the size of
  the largest item, and each item is centered in its cell. `padding` is the
  space between the frame and the cells.
- **Derived channels** work in rules and readouts like any other channel. Items
  without usable data are left out of `sum`, `min` and `max`.
- **Status:** without rules, a group takes its items' worst caution or warning.
  It's unavailable only when every item is unavailable. Rules on derived
  channels can raise it, for example "caution when 2 or more panels are
  offline".
- **Frame:** dim when the group is normal, in the status color otherwise, and
  dotted when unavailable. It's drawn above every line (`over_lines: false`
  puts it beneath them) and filled with the background, so a line crossing a
  frame passes out of sight under it, whatever the group's status: route a
  line through the gap between two items to carry it past a group.

### Enclosures

An enclosure frames elements that share a cabinet, such as a battery gateway's
grid relay and smart-circuit relays. Unlike a group's items, its members stay
ordinary elements: each is placed with its own `at` and keeps its own
connections, which cross the frame.

```yaml
- id: gateway
  type: enclosure
  contains: [grid_relay, ac_main, ac_aux]   # top-level symbols, groups, tiles or nodes
  padding: 12                               # frame to the members' boxes (default 12)
  name: GATEWAY                             # above the frame by default
  over_lines: false                         # pipes cross over the frame (default)
```

- The frame is sized at load time to its members' boxes plus `padding`.
- Its status is its members' worst caution or warning, unavailable only when
  every member is. While normal the frame is in the structure color (like
  floorplan walls, so it shows on paper too); otherwise it's drawn like a
  group's frame, in the status color.
- It has no channels or ports: lines connect to the members inside it. Pipes
  are drawn over the frame where they cross it; `over_lines: true` draws the
  frame over them instead, like a group's, but unfilled (its members show
  through), so the pipes stay visible inside it.

## Names and readouts

```yaml
name: {text: BATT, anchor: top, offset: [0, -2]}
readouts:
  - power                    # shorthand for {value: power}
  - {value: level, anchor: bottom}
  - {value: temp, format: "{:.1f} °C"}
```

- `value` is a channel name, and it must be bound.
- `format` is one of the named formatters, or a Python format string applied
  to the number:
  - `auto` (default): by the unit: `power` for W or kW, `data_rate` for a
    data rate, `percent` for %, otherwise `number`
  - `power`: W below 1000 and kW above; kW input is normalized
  - `data_rate`: bits per second, scaled to b/s, kb/s, Mb/s or Gb/s; any of Home
    Assistant's data rate units is converted (no unit: Mbit/s)
  - `percent`
  - `number`: up to 2 decimals plus the unit
  - `raw`: the state string as-is
- A binding's `unit` replaces the entity's `unit_of_measurement` (see
  Bindings).
- `abs` shows the magnitude. It's the default on lines, whose flow arrow shows
  direction (`abs: false` keeps the sign); symbol readouts keep the sign (a
  battery's power) unless `abs: true`.
- `with_flow: true` (line readouts) shows the value only while its direction's
  flow arrow is drawn: a `rate_back` readout with the backward arrow, any other
  with the forward one. Busy pages (the network) then label only what moves.
- Missing or non-numeric data shows `---`.

Names use the theme's label font and text color. Readouts use the element's
status color.

### Anchors

Nine positions around the element's bounding box:

```
  top-left           top            top-right
             ┌──────────────────┐
       left  │      center      │  right
             └──────────────────┘
 bottom-left        bottom        bottom-right
```

Edges are named by the edge (`top`, `left`), corners by row and column
(`top-left`). The same names are a box's ports.

- **Columns** set horizontal alignment so text grows away from the symbol: text
  in the left column ends at the anchor, the center column is centered, and text
  in the right column starts at the anchor.
- **Rows** set vertical placement: top-row text sits above the box, bottom-row
  text hangs below it, and center-row text is vertically centered on the anchor.
- **Stacking:** several labels at one anchor stack away from the box, in the
  order they are listed.
- **Offset:** `offset: [dx, dy]` nudges a single label.

Defaults:
- On symbols, the name goes `top` and readouts go `bottom`.
- On lines, labels attach to a point on the path at `along` (0 = first point,
  1 = last, default 0.5). They go `top` on horizontal segments and `right`
  on vertical ones; on a slanted segment they take the corner on the open
  side, clear of the line: `top-right` of a falling line, `top-left` of a
  rising one (a two-way line's other direction: the opposite corner).

## Status

These keys decide the element's status (normal, caution, warning):

```yaml
status:
  from: level                # channel for thresholds/map; default: the primary
  thresholds: battery_soc    # a defs name, or {warning_low, caution_low, caution_high, warning_high}
  map: {on: normal, off: caution}   # or a defs name
  default: caution           # level for states not in `map` (only with map; default normal)
  systems: [GRID]            # also take the worst *active* alert of these systems
  alerts: [battery_low]      # ...and of these alerts
  warning:
    any:                     # OR of the items below
      - all:                 # AND-group
          - {channel: state, eq: off}
          - grid_lost        # a named condition from defs
      - {channel: state, eq: tripped}
  caution:                   # a list: every item holds (AND)
    - {entity: sensor.grid_voltage, lt: 210}
```

`caution` and `warning` each take a list of conditions that must all hold,
or `{any: [...]}` for alternatives. There is no `normal`: it's what's left.

Thresholds use "at or beyond": a value equal to a limit takes that limit's
level, and warning limits win over caution limits.

**How the result is chosen:**
1. The most severe of the levels that hold and the referenced active alerts
   wins. This includes the levels `thresholds` and `map` give. Latched
   alerts don't count: an element shows the equipment's current state, while the
   latch shows on the annunciator.
2. If nothing matches and the primary channel has no data, the element is
   *unavailable* (gray, dotted).
3. Otherwise it is *normal*.

An explicit condition about missing data therefore beats the gray display.

### Conditions

Conditions are in **disjunctive normal form**: `any` is a list whose items
are single conditions, names of conditions from defs (a bare string:
`grid_lost`), or `{all: [...]}` groups. `when` (and a status level's list)
is one AND-group. An `all` group cannot appear inside another `all` group or
inside `when`.

A condition reads one value and applies exactly one predicate to it.

The value comes from one of:
- `channel: <name>`: one of this element's bound channels.
- `entity: <entity_id>`, with an optional `attribute: <name>`, or `stat` and
  `window` (a value from its statistics, as in bindings): any entity.

Predicates:

| Predicate | Example | Meaning |
|---|---|---|
| `eq`, `ne` | `{channel: state, eq: off}` | Equal or not equal. Numeric if both sides are numbers, otherwise case-insensitive text |
| `in`, `not_in` | `{channel: state, in: [off, tripped]}` | Membership in a list |
| `lt`, `le`, `gt`, `ge` | `{entity: sensor.soc, lt: 20}` | Numeric comparison |
| `between` | `{channel: power, between: [-50, 50]}` | Inclusive range |
| `unavailable` | `{entity: sensor.grid_power, unavailable: true}` | No usable data, or with `false`, has data |
| `older_than` | `{entity: sensor.door_last_seen, older_than: 25h}` | The value, a timestamp with a time zone, is older than this (`90s`, `15m`, `1h`, `7d`) |

`older_than` is judged at the time of evaluation: the runtime's clock for
alerts, the render time for status (`render --now` offline). It suits a
sleeping battery sensor's last contact or a last-backup time; `stale_after`
(Defs) is for entities that merely go quiet.

The numeric comparisons (`lt`, `le`, `gt`, `ge`) can also compare against
another value, times an optional `scale`, plus an optional `offset`, written
the same way as the value itself:

```yaml
# A room more than 3 degrees below its thermostat's setpoint:
- entity: sensor.bedroom_temperature
  lt: {entity: climate.upstairs, attribute: temperature, offset: -3}
# A port over 80% of the speed its link negotiated (same unit on both sides):
- {entity: sensor.port_8_rx, gt: {entity: sensor.port_8_link_speed, scale: 0.8}}
# On an element, against another of its channels:
- {channel: pressure, lt: {channel: prv_setting}}
```

Every predicate except `unavailable` is **false** when the value is missing,
including the value it's compared against. A condition therefore never
holds because of a dead sensor unless it asks about availability.

## Defs

```yaml
style:                       # house-wide drawing choices; see "Style"
  junctions: none            # dot (default) | none: no dot where lines meet
  tiles: {band: {width: 96, dots: false, clear: corner}}
  keys: {width: 110}
  themes: {lcd: {normal: "#8ec07c"}}

average: {sensor.battery_soc: false}   # house-wide; see "Displays"

bridge_zero:                 # house-wide: a 0 this soon after a non-zero reading is that reading
  sensor.switch_port_3_rx: 60s

placeholders:                # house-wide: used before Home Assistant has them
  - climate.upstairs_thermostat

glyphs: {...}                # house-wide: user-defined symbols (see "Glyphs")

stale_after:                 # house-wide; only in defs.yaml, not page-local defs
  default: 15m               # every entity (90, "90s", "15m", "1h", "7d"); see below before using
  entities:
    sensor.wind_speed: 1h
  groups:                    # one device: stale only once none of it has reported
    battery:
      after: 5m
      entities: [sensor.battery_power, sensor.battery_soc]

thresholds:
  battery_soc: {warning_low: 10, caution_low: 25}

maps:                        # named state maps, for 'map: unifi_device'
  unifi_device:
    states: {connected: normal, disconnected: warning}
    default: caution         # any other state; an element's own 'default' wins

conditions:
  grid_lost:
    when: [{entity: sensor.grid_power, unavailable: true}]
  grid_weak:
    any:
      - grid_lost
      - {entity: sensor.grid_voltage, lt: 210}
```

An entity not reported for longer than its `stale_after` limit is treated as
unavailable (dotted), so the page never shows an old value as if it were
current. Entities without a limit never go stale, so a `default` suits only a
house whose every entity changes often. The server sees reports of
an unchanged value only when it (re)connects: after that, Home Assistant
sends changes only, so a limit on its own really means "unchanged for". A
value that can hold steady (a battery's charge, a load at 0 W) belongs in a
group with a reading of the same device that changes on nearly every poll
(power): the group shares its latest report from an available member. An
entity has one limit: in `entities` or in one group.

`style` holds drawing choices for the whole house, so it goes in
`defs.yaml` only. `junctions` is about nodes (see "Nodes"); the rest is
under "Style".

### Style

Everything is optional; the values shown are the defaults.

```yaml
style:
  tiles:
    panel: {width: 108, dots: true, clear: column}   # alert tiles on the alerts page
    band: {width: 108, dots: true, clear: column}    # alert tiles in the band
    system: {width: 108, clear: column}              # system tiles (no severity dots)
    chars: 7                 # the longest label line (a label may have two)
    gap: [14, 16]            # between tiles: [across (the band), down]; or one number
  keys:
    width: 100               # each soft key, and each system plate
    height: 40               # the bottom strip: keys and banner
  themes:                    # a built-in theme's colors, by role; others keep the theme's
    lcd: {normal: "#8ec07c", caution: "#fabd2f", warning: "#fb4934",
          active: "#83a598", unavailable: "#928374", background: "#1d2021"}
```

- **Tiles:** `dots` are the severity dots down the left; `clear` puts a
  cleared tile's CLR in a `column` down the right or the top-right
  `corner`. A tile must be wide enough for `chars` characters between
  its side columns (108 for 7 with dots and a CLR column, about 76
  without either); every alert's labels must fit (`check` names the ones
  that don't). Tiles stay at least 10 apart, so e-paper attention rings
  never touch. The alert panel's columns follow the panel tile's width.
  Tiles are 48 tall.
- **Keys:** a system plate is a key wide (at least 80, so the labels fit;
  at most what fits beside the band's first tile and within an alert
  panel's column) and 40 tall. The strip is at least 24 tall. A page
  keeps its bottom `height` clear: `check` warns about an element there,
  and about a display whose banner is under 200 wide between its keys.
  An e-paper panel's own config places its keys in pixels
  (`examples/esphome/mfd-panel.yaml`: `KEY_X`, the touch rows): change
  them with `keys`.
- **Themes:** `lcd`, `mirror`, `eink_mono`, `eink_gray`, `eink_color`.
  Roles that differ in the theme must stay different (status never reads
  as another status); the mirror's background stays black; an e-paper
  display's panel must show every color its theme draws.

`bridge_zero` is for integrations that poll faster than a device refreshes
its counters (a switch port's rate reading 0 on every other poll, so the
live view flickers and averages read half). A reading of exactly 0 within
the limit after the entity's last non-zero reading counts as that reading;
a real drop to 0 shows once the limit has passed. Pages, averages and alerts
all see the bridged value.

`placeholders` lists entities the config uses before Home Assistant has them
(a thermostat not yet installed). They render as no data, like any missing
entity; `check --states`/`--ha` doesn't fail on them, `check --placeholders`
lists them with where they're used, and `check` warns about one that is used
nowhere or now exists (take it off the list).

Named conditions use the same `any` and `when` forms as alerts. They may name
each other (`when: [grid_lost, ...]`); cycles are errors.

A named condition used inside an AND-group is distributed back into DNF.
`all: [A, X]` where `X` is `B or C` becomes `(A and B) or (A and C)`.

Named conditions can refer to `channel:` values. Those channels are checked
where the condition is used, so they must be bound on every element that uses
it.

#### Held conditions

`for` holds a named condition: it shows a change only once the change has
lasted that long, and a blip back in between starts the wait over. One
duration holds both ways, or `on` and `off` set each (default 0). It suits
machinery with fixed delays and nothing to measure them by, such as a
furnace blower that starts after the burner and runs on after it:

```yaml
conditions:
  main_heating:
    when: [{entity: climate.main, attribute: hvac_action, eq: heating}]
  heat_blower:
    when: [main_heating]
    for: {on: 45s, off: 90s}   # or 'for: 60s' both ways
  main_running:                # the ducts flow while the blower runs
    any: [heat_blower, {entity: climate.main, attribute: hvac_action, in: [cooling, fan]}]
```

The server judges a held condition once for the whole house, on live
readings (never averaged ones), so it goes in `defs.yaml` and may use only
`entity`. Its change shows on time, not at the next 30 s tick. Wherever
it's used (status, flow, a binding, alerts, other conditions) it reads as
it's shown. Without a history (`render`, a restart) it shows its raw value
at once; `simulate` plays the delays. A fixed delay is a model, not a measurement: a failed
blower still shows air moving, so a sensor is better once there is one.


### Glyphs

A glyph is a symbol the house defines itself, for equipment the built-in
types don't cover. Glyphs live in `defs.yaml` only (not page-local `defs`),
and a page uses one by name as its `type`:

```yaml
glyphs:
  sump:
    size: [40, 48]                 # canvas units; shapes use this box, origin top-left
    active: ["on", running]        # states that count as active (default ["on"])
    channels: [power]              # extra numeric channels, for readouts and rules
    ports: {out: [20, 0]}          # each on one edge; it points out of that edge
    shapes:
      - {path: "M 2 12 L 2 46 L 38 46 L 38 12", outline: true}
      - {line: [6, 24, 34, 24]}
      - {circle: [20, 36, 7], outline: true, fill: active}
      - {rect: [30, 2, 8, 6], radius: 2, when: [fault]}
      - {text: SP, at: [10, 6], scale: 0.5}
```

```yaml
- {id: sump, type: sump, at: [540, 530], bind: {state: switch.sump_pump, power: sensor.sump_pump_power}}
- {id: discharge, type: line, from: sump.out, to: outlet.in}
```

- **Shapes**, each exactly one of: `rect: [x, y, w, h]` (`radius` rounds
  its corners), `circle: [cx, cy, r]`, `line: [x1, y1, x2, y2]`, `path`
  (SVG path data: commands and numbers only) and `text` (centered on `at`,
  `scale` times the theme's font size, default 0.75). A glyph can't contain
  another glyph.
- **Status draws them**, as on built-in symbols: color, the dotted no-data
  look and, for `outline` shapes, the status weight come from the theme and
  the element's status. Other strokes keep a fixed weight, as the fine marks
  inside built-in symbols do. A glyph sets no color or dashes: those carry
  status.
- `fill: active` fills a shape while the `state` channel reads one of the
  `active` states; `fill: solid` always. Lines and text take no fill.
- `when` limits a shape to some states (a fault flag, a blade along or
  across); with no data only shapes without `when` show.
- **Channels:** `state` (primary) plus the glyph's `channels`; bind any of
  them and use them in status rules and readouts like any symbol's.
- **Ports** sit on the box's edges (not corners); lines attach to them as
  `sump.out`, and the element's own `ports` offsets work on them. Edge and
  corner ports (`sump.left`, ...) work as on every symbol.
- **Checked at load:** shapes (except paths) stay inside `size`; a glyph
  can't take a built-in type's name; an element of a glyph type takes no
  `params` (there's no `mirror` for glyphs yet).

## Alerts

`alerts.yaml` declares the house's systems and the alerts grouped under them.
Each alert is a tile, headed by its system's plate on the alert panel and in
the band. The plate reads the system's id, which may contain `&` (`F&G`), as
any id but a display's may. On the alert panel tiles keep the order of the
file; the band puts lit ones first:

```yaml
systems: [GRID, BATT]          # a plate each, reading the id

alerts:
  - id: grid_lost
    severity: warning          # advisory | caution | warning
    system: GRID
    message: GRID POWER LOST   # the banner and the log
    short: LOST                # the tile (7 characters a line; default: message)
    when: [grid_lost]   # a named condition from defs; or conditions, as in status
  - id: exporting
    severity: advisory
    system: GRID
    message: EXPORTING TO GRID
    for: 1m                    # optional hold time, like 30, "30s", "5m"
    life_safety: false         # true: named first among alerts of its severity
    when: [{entity: sensor.grid_power, lt: -1000}]
```

- **Hold time:** with `for:`, an alert is raised only once its condition has
  held that long, and clears only once it has stopped holding that long. A
  blip in between restarts the wait, so a reading hovering at a threshold
  doesn't raise and clear over and over. Conditions are checked on every
  change and at least every 30 seconds, so a hold can run up to 30 seconds
  long. The alert's raise time is when the hold ran out.
- **Clearing:** with `clear:` (an AND list, like `when`), an active alert
  stays raised until `clear` holds, not merely until its condition stops:
  `when: [{entity: sensor.t, gt: 80}]` with `clear: [{entity: sensor.t, lt: 75}]`
  raises above 80 and clears below 75. It combines with `for:` and `levels`.
- **Life safety:** `life_safety: true` (smoke, CO, gas, a triggered alarm)
  puts an alert first among alerts of its severity, so the banner and the ACK
  key name it before anything else. Severity still comes first.
- An alert is raised while its condition holds. Conditions can only refer to
  `entity:` values, because alerts have no channels. They can name
  conditions from `defs.yaml`, but only ones that also refer to entities.
- Alerts never switch a display's page.
- Cautions and warnings **latch**: they stay raised until someone acknowledges
  them, even after the condition clears. Advisories clear on their own.
- One acknowledgement covers the whole house.
- `system` must be declared under `systems`.
- **Tiles:** an alert's tile reads its `short` label, or its message if that
  fits: up to 7 characters a line, wrapping at a space onto a second line
  (`GRID DIS` reads `GRID` over `DIS`, `BATT LO` stays on one). A longer
  label is a load error (`HIGH` → `HI`, `LOW` → `LO` usually make it fit). The system plate
  names the system, so the label needn't: `LOST` under GRID. Keep a system to
  about seven alerts so it fits a column of the alert panel.
- While any caution or warning is unacknowledged, an annunciator banner naming
  the most urgent one shows along the bottom 40 units of whatever page is
  displayed, so keep that strip clear on every page. Once everything is
  acknowledged, the banner turns quiet (outlined, without the attention cue)
  and names the most urgent caution or warning still active in a system the
  page doesn't show (in its band or alert panel), so a long outage stays in
  sight on every page.

### Parameterized alerts

An alert with `each` is one alert per instance, all on one tile: dark, it
reads the alert's `short` (`LEAK`); lit, it becomes a tile per lit instance
(`LEAK` over `BSM`, `LEAK` over `KTCH`), so a second wet sensor shows beside
the first.

```yaml
- id: leak
  severity: warning
  system: WATER
  message: LEAK DETECTED       # an instance's: LEAK DETECTED: BASEMENT
  short: LEAK                  # an instance's tile: LEAK over BSM
  each:
    - {entity: binary_sensor.leak_basement, short: BSM, name: BASEMENT}
    - {entity: binary_sensor.leak_kitchen, short: KTCH, name: KITCHEN}
  when: [{eq: on}]             # items without an entity test each instance's
- id: water_pressure
  severity: caution
  system: WATER
  message: WATER PRESSURE
  short: PRESS
  for: 2m
  each:                        # or each instance has its own condition
    - {short: LO, name: LOW, when: [{entity: sensor.water_pressure, lt: 30}]}
    - {short: HI, name: HIGH, when: [{entity: sensor.water_pressure, gt: 80}],
       severity: warning, for: 30s}   # an instance's own severity and hold
```

- Each instance is an alert of its own, `<id>.<short>` in lower case
  (`leak.bsm`), with the alert's severity, hold time and life safety: it is
  raised, latched, acknowledged (one ACK each) and logged on its own.
- An instance's `severity` and `for:` replace the alert's (not with
  `levels`). The shared tile has a dot for every severity any instance can show.
- `name` (default: `short`) ends the instance's message; `short` ends its
  tile label: on one line while every instance's label fits (7 characters,
  level `short`s included: `AC LO`), otherwise on two lines for all of them,
  the alert's `short` over the instance's (`LEAK BSM` and `PRESS LO` are 8,
  so those tiles have two). Each line must fit (7 characters).
- Give the condition on the alert (instances with an `entity`) or on each
  instance, not both. Inside the alert's condition, items with no `entity`
  or `channel` (and not a condition's name) test the instance's entity; a YAML anchor (`&sensors`,
  `*sensors`) lets two alerts share one list of instances.
- Status rules may name the alert (`alerts: [leak]`, any instance) or one
  instance (`alerts: [leak.bsm]`).

### Links

A link is something alerts depend on (the UniFi controller, the Z-Wave
network): a condition that holds while it is up. An alert that `requires` a
link that is down is frozen: it is neither raised nor cleared, logs nothing,
and its tile keeps its last look; a `for:` hold in progress starts afresh
once the link is back. The link going down is an ordinary alert of its own.

```yaml
links:
  unifi: {when: [{entity: sensor.gateway_state, eq: connected}]}
alerts:
  - id: switch_offline
    requires: [unifi]
    ...
```

Alerts freeze the same way, all of them, while Home Assistant is
disconnected.

### Levels

`levels` replaces `severity` and the condition: the alert is raised at the
highest level whose condition holds. Levels may be advisories, cautions
or warnings, one per severity; each may have its own `message` and `short`.

```yaml
- id: battery
  system: BATT
  message: BATTERY LOW
  short: LOW
  for: 5m
  levels:
    - {severity: caution, when: [{entity: sensor.soc, le: 25}]}
    - {severity: warning, message: BATTERY CRITICAL, short: CRIT,
       when: [{entity: sensor.soc, le: 10}]}
```

| While active | Then |
|---|---|
| Its level rises | It escalates: shows the higher severity and needs acknowledging again (ESCALATED in the log) |
| Its level falls, unacknowledged | It keeps showing the highest severity reached |
| Its level falls, acknowledged | It follows its level down, silently |
| It clears, unacknowledged | It latches at the highest severity reached |

An alert can start as an advisory and rise, following one thing from
information to attention instead of two alerts with separate bands:

```yaml
- id: radon
  system: AQI
  message: RADON ELEVATED
  short: RADON
  levels:
    - {severity: advisory, when: [{entity: sensor.radon_1y, gt: 2.7}]}
    - {severity: caution, message: RADON HIGH, short: RADON HI,
       when: [{entity: sensor.radon_1y, ge: 4}]}
```

While it shows an advisory it behaves as one: no acknowledgement, no
banner, START and END in the log. Once it rises it needs acknowledging,
latches at the highest severity reached, and once acknowledged follows its
level down silently (back at advisory, its end reads END). An alert that
never rises above advisory behaves exactly as an advisory always has.

An advisory or a caution can also escalate with time: `escalate: 30m`
shows it one severity above its lowest level (an advisory as a caution, a
caution as a warning) once it has been active that long (from when it was
raised). A warning can't escalate.

```yaml
- id: door_open
  severity: advisory
  escalate: 2h               # a caution once open that long
  ...
```

`for:` holds every change, escalation included: a reading hovering at a
level's limit doesn't escalate over and over. Parameterized alerts take
`levels` too (instances fill the levels' conditions, and level labels end
like the instance's: `DRY A`).

### Combining options

Durations (`for:`, `escalate`, and elsewhere `stale_after`, `refresh`) are
never negative; `escalate` is longer than 0.

| Together | Behavior |
|---|---|
| `for:` + `levels` | The hold delays every change: raising, escalating to a higher level, following a level down |
| `for:` + `escalate` | The `escalate` clock starts at the raise (after its hold); the escalation then waits out another hold. `for: 30m`, `escalate: 2h`: a warning 3 h after the condition began |
| `escalate` + `levels` | Escalates one step above the lowest level, with time, even while only the lowest level's condition holds; a higher level that holds still wins |
| `clear:` + its condition | The condition wins: the alert clears once its condition stops holding *and* `clear` holds |
| `clear:` + `levels` | Held only by `clear`, the alert sits at its lowest level (an unacknowledged peak still shows) |
| `requires` + `for:` | A link going down discards a hold in progress; it starts afresh once the link is back |
| `levels` + `each` | Instances fill every level's condition; an instance can't have its own condition then |
| Overlapping levels | The highest holding level wins; write each level's condition for its own severity (nothing can check that a warning limit is beyond the caution one) |

Load errors: `severity` with `levels` (or neither); two levels of one
severity; `escalate` on a warning (or on `levels` whose lowest is a
warning); an unknown link in `requires`; a condition on both the alert and an
instance; `severity` on an instance of an alert with `levels`.

### Logged state changes

Some changes aren't alerts but belong beside them in the log, such as
arming and disarming. List those entities under `log` in `alerts.yaml`:

```yaml
log:
  - {entity: alarm_control_panel.house, label: ALARM PANEL, system: SEC}
  - {entity: valve.main_water, label: MAIN WATER, system: WATER}
```

Each change becomes an information row (`ALARM PANEL  ARMED AWAY`) under its
system, with no severity mark, kept as long as alert history. The first
state seen after starting only sets a baseline, so restarts log nothing, and
nothing is compared while Home Assistant is disconnected.

### Time of day

mfdhome reads no clock for conditions: schedules come from Home Assistant. A
Schedule helper (on during its blocks) or a Times of the Day binary sensor
goes in the condition like any entity:

```yaml
- id: garage_open_at_night
  severity: caution
  system: SEC
  message: GARAGE OPEN AT NIGHT
  short: GARAGE
  for: 10m
  when:
    - {entity: cover.garage_door, eq: open}
    - {entity: schedule.night, eq: "on"}
```

An element colored by time does it through such an alert:
`status: {alerts: [garage_open_at_night]}`.

### Choosing a severity

A **warning** is a hazard to people or property happening now. A **caution**
needs attention soon or means something isn't as it should be. An
**advisory** is information that clears itself; with `levels` or
`escalate` it can rise to a caution when the same thing gets worse or lasts
(see "Levels"). Every alert on a sensor that
can bounce gets a `for:` hold time. Status (what a symbol shows now) is kept
separate from alerts (what latches and needs acknowledging). On security and
life-safety systems a sensor that stops reporting is a caution, not just gray.
One fault raises one alert: a device behind one that is already down, or
every device when their controller can't be reached, is left to that one's
alert (see the NET alerts in `examples/config/alerts.yaml`).

| System | Warning | Caution | Advisory |
|---|---|---|---|
| LEAK | leak sensor wet | leak sensor offline | sensor battery low |
| WATER | | main shut off unexpectedly; continuous flow with nothing in use (`for: 30m`); pressure out of range (`for: 2m`); water heater not heating (`for: 1h`) | filter/softener service due; irrigation running |
| GAS | gas or CO detected | detector offline | |
| HVAC | no heat with the house below a freeze-risk temperature | a zone can't reach setpoint (more than 3° off, `for: 30m`); thermostat offline | filter overdue; humidity out of range |
| SEC | alarm triggered | armed with a zone open; zone tamper or trouble; panel offline | zone battery low; door left open (`for: 10m`) |
| FIRE | smoke detected | detector offline or trouble | detector battery low |
| NET | internet down (`for: 2m`); network controller unreachable | a switch, access point or the LoRa radio offline (`for: 5m`) | slow link speed; a mesh repeater gone quiet |

## Displays

`displays.yaml` lists the physical displays the server drives:

```yaml
displays:
  workshop:
    theme: lcd                 # lcd | mirror | eink_mono | eink_gray | eink_color
    size: [1280, 800]          # pixels
    pages: [status, electrical]   # what a viewer can select; the first is home
    alerts_page: status        # where the ALERTS key goes; default: home
  hallway:
    theme: mirror
    size: [1920, 1080]
    home: electrical           # no 'pages': fixed to its home page
  main_floor:
    theme: eink_mono
    size: [800, 480]           # the panel's own resolution
    pages: [status, electrical]
    panel: mono                # e-paper: served as PNG snapshots
    refresh: 5m                # how often the image is redrawn (panels only; default 5m)
    average: 5m                # averaging window: default 'refresh' on panels, live
                               # elsewhere; 0 for live values, at most 1h
```

`attention: flash | pulse` on a browser display sets how it marks something
unacknowledged: a blink (1 s) or a slow fade (2.5 s). The default is the
theme's: `lcd` flashes, `mirror` pulses. E-paper always draws a ring.

```yaml
displays:
  phone: {theme: lcd, size: [915, 412], pages: [status], attention: pulse}
```

**Taller displays.** Pages are usually drawn on a 5:3 canvas. On a display
proportionally taller (a 4:3 e-paper panel), the canvas grows to the
display's shape: the page keeps the top, the bottom strip (banner, keys,
stamp) moves to the display's bottom, and the band between holds the
alerts of the page's `annunciator` systems, in rows of eight slots 14 apart
(two rows on the E1003): each system's plate, then its tiles. Unlike the
alert panel's fixed order, the band sorts each system's tiles: lit ones
first, worst first (unacknowledged before acknowledged, active before
cleared), then dark ones in the order of `alerts.yaml`. Each system gets
its own row while rows remain for the rest; after that, a short one shares
a row if it fits whole. A long one wraps under its own tiles, a line leading
from its plate, but only into rows no later system needs; past that, dark
tiles give way from the end (put the least telling last in `alerts.yaml`)
and lit ones that don't fit are counted on a `+N` tile. A page without `annunciator` (the alerts page, the log) has no
band. A display that's only slightly taller (less than a tile row's worth),
or wider, shows the page centered with margins.

A display with an averaging window shows each measurement averaged over
the window ending now, instead of its latest reading: a slow display isn't
left showing a passing spike or lull until its next refresh. Panels average
over their `refresh` by default; browser displays are live unless given an
`average` (a short one, such as `30s`, can calm a jittery reading on the
mirror). Only Home Assistant measurements are averaged (`state_class:
measurement`); totals, on/off and text states and attributes show as they
are now. An entity with no data now shows no data. Status rules judge the
averaged values, so a color always matches the number shown; alerts always
judge live readings. Override the choice per entity in `defs.yaml`:

```yaml
average:
  sensor.battery_soc: false     # show live
  sensor.template_power: true   # a template sensor without a state_class
```

A display shows one page at a time and stays on it until a viewer selects
another. Pages are never cycled automatically, and alerts never switch pages;
the annunciator banner overlays whatever page is showing. `home` (default:
the first of `pages`; give one or the other) and `alerts_page` are always
selectable.

### Soft keys

Every display with more than one page has four keys; a display with one
page (like the mirror) has none. The keys share the bottom 40-unit strip with the
banner, so they cost no page space. Like the bezel keys of an MFD, keys are
positions (1 to 4, left to right) whose labels change with the page:

```
alerts page:    [◀ PREV][ ACK ]    banner   [ LOCK  ][NEXT ▶]
log pages:      [◀ PREV][▲ PG UP]  banner   [▼ PG DN][NEXT ▶]
other pages:    [◀ PREV][ALERTS]   banner   [ LOCK  ][NEXT ▶]
```

| Key | What it does |
|---|---|
| PREV / NEXT | Step through `pages` in order, wrapping around. Always keys 1 and 4, so every page can be left. |
| ALERTS | Jumps to `alerts_page`. It lights in the alert's color, with the attention cue, while a caution or warning is unacknowledged. |
| ACK | On the alerts page, in place of ALERTS: acknowledges the alert the banner names, one per press. Lit like ALERTS. |
| LOCK | Toggles the lock. While locked, every key except LOCK (and every tap) is ignored, enforced by the server, and the key reads LOCKED. |
| PG UP / PG DN | On a page with an alert log: older and newer entries. |

Lock state isn't saved, so displays start unlocked. A locked display can't
change pages, so it never reaches a page without LOCK. Besides ACK, alerts
can be acknowledged by tapping the banner or a tile.

### E-paper panels

A display with a `panel` is an e-paper device that fetches PNG or QOI
snapshots instead of a live page (see [running.md](running.md#e-paper-displays)).
The image is the display's `size` and uses only the panel's colors, without
dithering:

| Panel | Colors | Theme |
|---|---|---|
| `mono` | black, white | `eink_mono` |
| `gray4` | 4 grays | `eink_mono` or `eink_gray` |
| `gray16` | 16 grays | `eink_mono` or `eink_gray` |
| `spectra6` | black, white, red, yellow, blue, green | `eink_mono` or `eink_color` |

The theme must draw only colors the panel can show; `mfdhome check` reports
anything else. `eink_color` uses the six inks directly: green normal, yellow
caution, red warning, blue active, black dotted for no data. `eink_gray`
keeps `eink_mono`'s cues (weight, fill, patterns) but draws walls, rooms,
stairs and cabinets, and no data, in dark gray and unlit tiles in light gray,
so they recede. A taller panel grows the canvas (see "Taller displays"
above); a wider one shows the page centered, with margins in the background
color.

The soft-key labels are still drawn along the bottom strip when the display
has more than one page, so hardware buttons mounted beneath them are
labelled.
