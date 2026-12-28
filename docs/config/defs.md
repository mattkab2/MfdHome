# Defs

`defs.yaml` holds names shared by every page and alert, and settings that apply to the whole house.
Every key is optional:

| Key | Holds | Allowed in a page's `defs` |
|---|---|---|
| [`thresholds`, `maps`](#thresholds-and-maps) | Named limits and state maps | yes |
| [`conditions`](#conditions) | Named conditions | yes, without `for` |
| [`stale_after`](#stale-data) | When old data counts as missing | no |
| [`average`](#averaging-overrides) | Which entities are averaged | no |
| [`bridge_zero`](#false-zeros) | Zeros to ignore | no |
| [`placeholders`](#placeholders) | Entities that don't exist yet | no |
| [`style`](#style) | Tile sizes, keys and colors | no |
| [`glyphs`](#glyphs) | Your own symbols | no |

## Thresholds and maps

A set of limits or a state map can be named and then used by any element's [`status`](pages.md#status):

```yaml
thresholds:
  battery_soc: {warning_low: 10, caution_low: 25}

maps:
  unifi_device:
    states: {connected: normal, disconnected: warning}
    default: caution                 # any other state
```

An element uses them by name, as in `status: {thresholds: battery_soc}` or `status: {map: unifi_device}`.
A `default` on the element takes precedence over the map's.

## Conditions

A named condition is written with `when` or `any`, as described in [values.md](values.md#combining-conditions):

```yaml
conditions:
  grid_lost:
    any:
      - {entity: sensor.grid_power, unavailable: true}
      - {entity: binary_sensor.grid_connected, eq: off}
```

Named conditions can use each other, but not in a cycle.
One that reads a `channel` can only be used on elements that bind that channel.

### Held conditions

`for` makes a named condition wait before it changes.
It suits machinery that has fixed delays and no sensor, such as a furnace blower that starts after the burner and runs on after it stops:

```yaml
conditions:
  heat_blower:
    when: [{entity: climate.main, attribute: hvac_action, eq: heating}]
    for: {on: 45s, off: 90s}         # or 'for: 60s' for both
```

The server evaluates a held condition once for the whole house, using live readings.
For this reason it must be defined in `defs.yaml`, and it may only refer to `entity` values.
`render` and a restarted server have no history, so they start from the raw value.

A fixed delay is a model rather than a measurement.
If the blower fails, the page still shows air moving, so replace the condition with a sensor when one is available.

## Stale data

`stale_after` marks an entity as unavailable when it hasn't been reported for too long, so that a page never presents an old value as current:

```yaml
stale_after:
  entities:
    sensor.wind_speed: 1h
  groups:
    battery:
      after: 5m
      entities: [sensor.battery_power, sensor.battery_soc]
```

Take care with values that hold steady.
Home Assistant only sends changes, so a full battery's charge looks the same as a sensor that has died.
To tell them apart, put the steady value in a group with a reading from the same device that changes often.
A group goes stale only when none of its entities has been reported.

An entity without a limit never goes stale.
`default` sets a limit for every other entity, and is only suitable if all of them change often.
Each entity can have one limit, either of its own or from one group.

## Averaging overrides

[Averaging](displays.md#averaging) applies to entities with `state_class: measurement`.
`average` overrides this for an entity:

```yaml
average:
  sensor.battery_soc: false          # always show live
  sensor.template_power: true        # a template sensor with no state_class
```

## False zeros

Some integrations poll a device faster than it refreshes its counters, so that every other reading is 0.
The live value then flickers, and an average reads about half.
`bridge_zero` ignores such a zero for a limited time:

```yaml
bridge_zero:
  sensor.switch_port_3_rx: 60s
```

A 0 that arrives within 60 s of the last nonzero reading counts as that reading.
A real drop to 0 therefore appears once the limit has passed.
Pages, averages and alerts all use the corrected value.

## Placeholders

`placeholders` lists entities that the config uses before Home Assistant has them:

```yaml
placeholders:
  - climate.upstairs_thermostat
```

They are drawn as having no data, and `check` doesn't count them as missing.
`check` does warn when a placeholder has come to exist, or is no longer used, so that it can be removed from the list.
`check --placeholders` lists them all, with the places that use them.

## Style

`style` changes sizes and colors for the whole house.
This example shows every key with its default:

```yaml
style:
  junctions: dot                     # or none: no dot where lines meet
  tiles:
    panel: {width: 108, dots: true, clear: column}   # alert tiles on the alert panel
    band: {width: 108, dots: true, clear: column}    # alert tiles below a page
    system: {width: 108, clear: column}              # system tiles
    chars: 7                         # characters in a line of a label
    gap: [14, 16]                    # between tiles: across the band, and down
  keys:
    width: 100                       # soft keys and system plates
    height: 40                       # the bottom strip, with the keys and banner
  themes:
    lcd: {normal: "#8ec07c", caution: "#fabd2f", warning: "#fb4934",
          active: "#83a598", unavailable: "#928374", background: "#1d2021"}
```

**Tiles:** `dots` are the severity dots, and `clear` puts the `CLR` mark in a `column` at the right or in the top-right `corner`.
A tile must be wide enough for `chars` characters between them.
With 7 characters that is 108 units with both, and about 76 with neither.
Tiles must be at least 10 units apart, so that the rings on e-paper and other panels don't touch.

**Keys:** a key must be at least 80 wide and the strip at least 24 tall.
`check` warns when an element lies in the strip, or when the keys leave less than 200 units for the banner.
An e-paper panel's own firmware also places its keys, so change `KEY_X` in its ESPHome config to match.

**Themes:** a theme that isn't listed keeps its colors, as does any role left out.
Two roles that differ in the theme must stay different, because a status must never look like another.
The mirror's background stays black, and an e-paper theme can only use colors that its panel can show.

## Glyphs

A glyph is a symbol that you define, for equipment that has no built-in type.
It is drawn from simple shapes in a box of its own:

```yaml
glyphs:
  sump:
    size: [40, 48]
    channels: [power]
    ports: {out: [20, 0]}
    shapes:
      - {path: "M 2 12 L 2 46 L 38 46 L 38 12", outline: true}
      - {line: [6, 24, 34, 24]}
      - {circle: [20, 36, 7], outline: true, fill: active}
      - {rect: [30, 2, 8, 6], radius: 2, when: [fault]}
      - {text: SP, at: [10, 6], scale: 0.5}
```

A page then uses the glyph's name as a `type`:

```yaml
- {id: sump, type: sump, at: [540, 530], bind: {state: switch.sump_pump, power: sensor.sump_pump_power}}
- {id: discharge, type: line, from: sump.out, to: outlet.in}
```

| Key | Meaning |
|---|---|
| `size` | Width and height in canvas units. Shapes and ports are measured from the box's top-left corner. |
| `active` | States that count as active; default `[on]` |
| `channels` | Numeric channels, in addition to `state`, which is the primary one |
| `ports` | Named points on the box's edges, but not at its corners |
| `shapes` | What to draw, in order |

Each shape is exactly one of these:

| Shape | Value |
|---|---|
| `rect` | `[x, y, width, height]`; `radius` rounds the corners |
| `circle` | `[center x, center y, radius]` |
| `line` | `[x1, y1, x2, y2]` |
| `path` | SVG path data, with commands and numbers only |
| `text` | A string centered on `at`; `scale` is relative to the theme's font (default 0.75) |

Three keys control when and how a shape is drawn:

- `outline: true` gives a shape the weight of the element's status. Mark the glyph's main outline with it.
- `fill: active` fills a shape while `state` is one of the `active` states, and `fill: solid` always does. Lines and text can't be filled.
- `when` draws a shape only in the listed states, such as a fault flag.

A glyph can't set colors or dashes, because the element's status decides those.
It takes no `params`, including `mirror`, and can't reuse the name of a built-in type.
Shapes other than paths must stay inside `size`.
