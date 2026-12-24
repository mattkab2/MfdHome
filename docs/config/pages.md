# Pages

Each file in `pages/` defines one page, and the file name is the page's id.

```yaml
# pages/electrical.yaml
title: ELEC                          # drawn at the top left
annunciator: [GRID, BATT]            # optional: alerts shown below the page
elements: [...]
```

| Key | Meaning |
|---|---|
| `title` | Drawn centered on (80, 40). No element can have the id `title`. |
| `elements` | What the page shows, described below |
| `annunciator` | Systems this page is about, most relevant first. A [taller display](displays.md#taller-displays) shows their alerts below the page. |
| `canvas` | The page's logical size; default `{width: 1000, height: 600}` |
| `defs` | [Thresholds, maps and conditions](defs.md) for this page only. They can't reuse a name from `defs.yaml`. |

Keep the bottom 40 units of every page clear, because the alert banner and the soft keys are drawn there.

## Elements

Every element has an `id`, unique on the page, and a `type`.
What sets its position depends on the type:

| Type | Is | Placed by |
|---|---|---|
| A [symbol](symbols.md) or [glyph](defs.md#glyphs) | A piece of equipment or a sensor | `at`: its center |
| [`line`](#lines) | A pipe, cable, duct or radio link | `from` and `to` |
| [`node`](#nodes) | A point where lines meet | `at`: the point |
| [`group`](#groups) | Items laid out in a grid | `at`: its top-left corner |
| [`enclosure`](#enclosures) | A frame around other elements | Its members |
| [`text`](#text) | A fixed label | `at`: the point it is aligned to |
| [`tile`](#system-tiles) | One system's alerts | `at`: its center |
| [`alert_panel`](#alert-panel), [`alert_log`](#alert-log) | Every alert, or their history | `at`: the top-left corner, with `size` |
| [`room`](#floorplans), [`wall`](#floorplans) | Floorplan structure | `points` |

## Symbols

A symbol draws one piece of equipment.
This example uses most of the keys that a symbol accepts:

```yaml
- id: shutoff
  type: ball_valve
  at: [410, 200]
  orientation: vertical              # default horizontal
  params: {actuated: true}           # settings of this type
  bind: {state: valve.main_water}
  name: {text: MAIN, anchor: bottom}
  status: {map: {open: normal}, default: caution}
  readouts: [state]
  ports: {out: {offset: 4}}          # rarely needed, see Ports
```

[symbols.md](symbols.md) lists each type with its size, channels, ports and params.
The first channel listed there is the **primary** channel.
When it is bound but has no usable value, the symbol is drawn gray and dotted.

## Names and readouts

A `name` is a fixed label, and `readouts` lists the channels to print:

```yaml
name: {text: BATT, anchor: top, offset: [0, -2]}
readouts:
  - power
  - {value: level, anchor: right}
  - {value: temp, format: "{:.1f} °C"}
```

| Readout key | Meaning |
|---|---|
| `value` | The channel to print, which must be bound |
| `format` | How to print it; default `auto` |
| `abs` | Print the magnitude. The default is true on lines, whose arrow shows the direction, and false elsewhere. |
| `anchor`, `offset`, `along` | Where to print it, described [below](#anchors) |
| `with_flow` | On a line with `flow`, print the value only while its direction's arrow is drawn |

`format` is a Python format string for the number, or one of these names:

| Format | Prints |
|---|---|
| `auto` | `power`, `data_rate` or `percent` if the unit calls for it, otherwise `number` |
| `power` | W below 1000 and kW above |
| `data_rate` | b/s, kb/s, Mb/s or Gb/s, converted from any Home Assistant data rate unit; a value with no unit is taken as Mbit/s |
| `percent` | A whole number and `%` |
| `number` | Up to 2 decimals and the unit |
| `raw` | The state, as text |

Missing data prints as `---`.
Names use the theme's text color, while readouts use the element's status color.

### Anchors

`anchor` places a label at one of nine positions around the element's box:

```
  top-left           top            top-right
             ┌──────────────────┐
       left  │      center      │  right
             └──────────────────┘
 bottom-left        bottom        bottom-right
```

Text grows away from the box, so a label at `right` starts at the box and one at `left` ends there.
Several labels at one anchor stack in the order they are listed, and `offset: [dx, dy]` moves a single label.
On a symbol, the name defaults to `top` and readouts to `bottom`.

On a line, labels attach to a point on the path.
`along` chooses the point, from 0 at the first end to 1 at the last, with a default of 0.5.
The default anchor is `top` on a horizontal segment and `right` on a vertical one.
On a diagonal, it is whichever top corner keeps the label clear of the line.

## Status

`status` decides whether an element is normal, caution or warning.
There are several ways to set it, and they can be combined:

```yaml
status:
  thresholds: {warning_low: 10, caution_low: 25}   # limits on the primary channel
```

```yaml
status:
  map: {on: normal, tripped: warning}              # levels for listed states
  default: caution                                 # any other state (default normal)
```

```yaml
status:
  caution: [grid_lost]                             # every condition holds
  warning: {any: [{channel: state, eq: tripped}, {channel: state, eq: off}]}
```

| Key | Meaning |
|---|---|
| `thresholds` | `warning_low`, `caution_low`, `caution_high` and `warning_high`, or the name of a set in [defs](defs.md#thresholds-and-maps). A value equal to a limit has reached it. |
| `map`, `default` | A level for each state, or the name of a map in defs |
| `from` | The channel that `thresholds` and `map` read; default the primary |
| `caution`, `warning` | [Conditions](values.md#conditions): a list that must all hold, or `{any: [...]}` |
| `systems` | Take the worst active alert of these systems |
| `alerts` | Take the worst of these alerts, while active |

The most severe result wins.
If nothing calls for a caution or warning and the primary channel has no data, the element is *unavailable*, drawn gray and dotted.
Otherwise it is normal.
A condition that tests for `unavailable` therefore takes precedence over the gray look.

Only active alerts count here.
An alert that has cleared but not been acknowledged stays lit on its tile, while the element returns to showing the equipment as it is.

## Lines

A line joins two endpoints and shows what flows between them:

```yaml
- id: grid
  type: line
  from: [80, 260]
  to: main_breaker.in
  bind: {rate: sensor.grid_power}
  flow: {threshold: 10}
  tag: AC
  name: {text: GRID, along: 0, anchor: left}
  readouts: [rate]
```

| Key | Meaning |
|---|---|
| `from`, `to` | A coordinate, a node's id, or `element.port` |
| `via` | Bend points, for a path other than the automatic one |
| `draw` | `cased` (default), `plain` or `wavy` |
| `flow` | When the line shows flow, described [below](#flow) |
| `tag` | Up to 4 characters naming what the line carries |

A line also takes `bind`, `name`, `status` and `readouts`, as a symbol does.

### Routing

Without `via`, a line between aligned endpoints is straight.
Any other line has one right-angle bend:

- It leaves the `from` port in the direction that port faces.
- If `from` is a node or a coordinate, it enters the `to` port head-on instead.
- If neither end has a direction, it goes horizontally first.

For any other path, list the bends in `via`.
Segments between those points can be diagonal.

### Ports

An endpoint `element.port` attaches the line to an element.
Symbols, tiles and groups all have ports named after the anchors: `top`, `bottom`, `left`, `right` and the four corners.
Many symbols add named ports such as `in` and `out`, listed in [symbols.md](symbols.md).
Edge ports face outward, which routing follows, while corners have no direction.

`ports` slides a port along its edge when a line would otherwise need an extra bend.
A positive offset moves it right or down:

```yaml
- id: floor_2
  type: group
  ports: {bottom: {offset: 40}}
```

Every line on that port uses the new position.
A named port such as `in` can be moved in the same way, but a corner can't.
The port must stay on the element's box.

### Look

`draw` sets the shape of a line according to what it carries:

| `draw` | Drawn as | For |
|---|---|---|
| `cased` | A hollow pipe | Power, water, air or data |
| `plain` | A single stroke | Sensing and minor connections |
| `wavy` | A stroke along a sine wave | Radio links |

A `tag` such as `CW`, `GAS` or `SA` is drawn on a small plate a quarter of the way along the line.
`{text: HW, along: 0.7}` moves it.
Tags exist because color can't tell media apart: color and pattern are both reserved for status, and neither can be set.

Status changes the pattern as well as the color, so that it can be read on a display with no color:

| Status | Pattern |
|---|---|
| Normal, no flow | Solid walls with a hollow core |
| Normal, flowing | A solid core, in the active color |
| Caution | A dashed core, flowing or not |
| Warning | Hatched across the whole pipe; a plain or wavy line gains walls |
| Unavailable | Dotted |

### Flow

`flow` makes a line show flow, with a solid core and a half-arrow (a harpoon) beside it.
By default the flow comes from the `rate` channel, which holds whatever the line carries, such as W or gal/min:

```yaml
bind: {rate: sensor.grid_power}
flow: {threshold: 10}
```

The line flows while the magnitude of `rate` is above `threshold`.
A positive rate flows from `from` toward `to`, and a negative one flows back.
`flow: true` uses a threshold of 0, so any nonzero rate counts.
Set a threshold when a sensor hovers around zero.

| Key | Meaning |
|---|---|
| `threshold` | The magnitude above which the line flows; default 0 |
| `from` | The channel to read; default `rate` |
| `reverse` | `true` swaps the direction |
| `while` | A list of conditions that must hold for the rate to count |
| `when`, `any` | Take flow from a condition instead of a rate |
| `arrow` | `false` for no harpoon, or `{along: 0.8}` to place it |

`while` is for a line that can't always carry something, such as a feeder whose relay is open.
It matters on a display that shows [averages](displays.md#averaging), where a reading from before an outage can keep the average above the threshold after the relay has opened.
The condition is judged on live values:

```yaml
flow:
  threshold: 10
  while: [{entity: binary_sensor.grid_connected, eq: on}]
```

The harpoon sits beside the line, level with its first readout and on the opposite side.
Remove it on a short run between two pieces of equipment, where it adds nothing.
`check` warns when a harpoon is hidden under a group's frame.

#### Flow from a condition

A duct or a gas line often has no measurement.
In that case, give the condition under which it flows.
Such a line has no rate, so it takes no `threshold`, `from` or `while`:

```yaml
- id: supply
  type: line
  from: furnace.supply
  to: trunk
  flow:
    when: [{entity: climate.main, attribute: hvac_action, in: [heating, cooling, fan]}]
```

#### Two-way lines

Some links report each direction separately, as a network port does for download and upload.
Bind the second direction to `rate_back`.
Each rate is then a magnitude in its own direction, with its own harpoon on its own side of the line:

```yaml
- id: to_core
  type: line
  from: gateway.right
  to: core_switch.left
  bind: {rate: sensor.port_1_rx, rate_back: sensor.port_1_tx}
  flow: {threshold: 1}
  readouts: [rate, rate_back]        # rate above the line, rate_back below
```

`threshold` applies to both directions, and `reverse` swaps them.
A condition can't drive a two-way line.

### Links with a state

Some links have a state but no measurement, such as a radio link that is either up or down.
Bind the `state` channel for these.
When `rate` isn't bound, `state` is the primary channel, so `map` reads it directly.
When both are bound, add `from: state` to the status:

```yaml
- id: rf
  type: line
  from: radio.right
  to: repeater.left
  draw: wavy
  bind: {state: binary_sensor.repeater_online}
  status: {map: {on: normal, off: caution}}
```

### Nodes

A node is a point where lines meet, such as a bus:

```yaml
- {id: bus, type: node, at: [500, 300]}
```

Lines use its id without a port, as in `to: bus`.
A dot is drawn where three or more lines meet, unless [`style`](defs.md#style) turns the dots off.

## Groups

A group lays out similar items in a grid and treats them as one element:

```yaml
- id: array
  type: group
  at: [348, 30]
  grid: {columns: 6, gap: 8}
  name: {text: SOLAR, anchor: left}
  channels:
    power: {sum: power}
    offline: {count: unavailable}
  status:
    caution: [{channel: offline, ge: 2}]
  readouts: [power]
  item_defaults: {type: solar_panel}
  items:
    - {id: p1, bind: {power: sensor.pv_p1_power}}
    - {id: p2, bind: {power: sensor.pv_p2_power}}
```

| Key | Meaning |
|---|---|
| `grid` | `columns` per row, and the `gap` between cells: one number or `[x, y]`, default 16. Each cell is the size of the largest item. |
| `items` | Symbols, tiles or nested groups, listed one by one. An item takes no `at` or `ports`. |
| `item_defaults` | Keys merged into every item |
| `channels` | Values derived from the items: the `sum`, `min` or `max` of an item channel, or the `count` of items with a status |
| `padding` | Space between the frame and the cells; default 12 |
| `frame` | `outline` (default) or `none` |
| `over_lines` | Whether the frame is drawn over lines; default true |

Lines connect to the group's own ports, and never to an item.
Derived channels work like any other in conditions and readouts, and items without data are left out of `sum`, `min` and `max`.

A group with no `status` takes the worst caution or warning of its items, and it is unavailable only when every item is.
A group has no primary channel, so `thresholds` and `map` need a `from`.

The frame hides any line that crosses it, so that a duct can pass behind a floor.
To let a line show through, route it through the gap between two items' cells or set `over_lines: false`.

## Enclosures

An enclosure draws a frame around elements that share a cabinet:

```yaml
- id: gateway
  type: enclosure
  contains: [main_breaker, ats]
  name: GATEWAY
```

Unlike a group's items, the members keep their own places and their own connections.
They can be top-level symbols, groups, tiles or nodes.
The frame is fitted to their boxes plus `padding`, which defaults to 12.
It takes its members' worst status, and has no channels or ports of its own.
Lines are drawn over the frame, unless `over_lines: true` puts the frame on top.
The frame isn't filled, so the lines inside it stay visible either way.

## Text

A `text` element is a fixed label:

```yaml
- {id: floor_label, type: text, at: [254, 420], text: 1ST FLOOR, align: middle}
```

`align` is `start`, `middle` (default) or `end`.

## Alert elements

Three elements show alerts.
Most houses need one page with an alert panel, one with an alert log, and no separate tiles.

### Alert panel

An alert panel shows every alert as a tile, framed by system:

```yaml
- id: alerts
  type: alert_panel
  at: [30, 54]
  size: [940, 502]                   # six columns
  systems: [FIRE, GAS, SEC]          # optional: these, in this order
```

Each frame carries a plate with the system's id, and tiles keep the order of `alerts.yaml`.
A system's frame is 46 units tall plus 64 per tile, and systems stack in a column while they fit.
On a display taller than the page, the box extends down to the soft keys.
When a column is too short, dark tiles are dropped first.
Lit tiles are never dropped, and any that don't fit are counted on a `+N` tile.

A tile shows its alert as follows:

| Tile | Meaning |
|---|---|
| Dark | The alert is inactive |
| Lit | The alert is active, in the color of its severity |
| `CLR` up the right side | The alert has cleared but isn't acknowledged |
| Flashing, pulsing or ringed | The alert needs acknowledging |
| Dotted | Nothing the alert reads has data |

The dots down the left side show how serious the alert can become.
There is one for each severity it can reach, with advisory at the bottom and warning at the top.
When the alert is lit, the dots are filled up to its present severity, so a hollow dot means it can still get worse.

### System tiles

A `tile` shows the worst alert of one system.
It is useful on a page about something else:

```yaml
- {id: grid_tile, type: tile, at: [224, 232], system: GRID, label: GRID TIE}
```

`label` defaults to the system's id, and follows the same [length limit](alerts.md#tile-labels) as an alert's.
A tile is 108 x 48 units and has no severity dots.
For a block of tiles, use a group with no frame:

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

A tile's id within a group defaults to its system.

### Alert log

An alert log lists what alerts have done, newest first:

```yaml
- id: log
  type: alert_log
  at: [40, 56]
  size: [920, 480]
  systems: [GRID, BATT]              # optional: only these
```

There is one row for each change.
Cautions and warnings read RAISED, ESCALATED, CLEARED and ACK, while advisories read START and END.
[Logged state changes](alerts.md#logged-state-changes) appear as well.
A log without `systems` also shows when Home Assistant's connection was lost and restored.

An alert that is raised again within 5 minutes of clearing folds into a single FLAPPING row.
A thin rule separates events more than a minute apart.
Rows that don't fit go on further pages, which the soft keys turn: PG DN to older entries, PG UP back to newer ones.

List the log page last in a display's `pages`.
PREV from the home page then opens it.

## Floorplans

A floorplan is an ordinary page that adds rooms and walls:

```yaml
- {id: living, type: room, name: LIVING, points: [[80, 80], [420, 80], [420, 300], [80, 300]]}
- {id: outside, type: wall, exterior: true, points: [[80, 80], [760, 80], [760, 520]]}
- id: front_door
  type: opening
  at: [80, 190]                      # the middle of the opening, on the wall
  orientation: vertical
  params: {kind: door, length: 44, swing: right}
  bind: {state: binary_sensor.front_door}
  status:
    caution: [{channel: state, eq: on}, armed]
```

A `room` is a polygon, and its `name` is centered unless `label_at` gives another point.
It has no channels, but its `status` can use alerts and entity conditions, so that a room can light up with its smoke alarm.
A `wall` is a line of points, drawn heavier with `exterior: true`.

Doors, windows, stairs and the alarm panel are [symbols](symbols.md#floorplan-and-security).
The structure is drawn in a color that recedes, so only things that report take a status color.
