# Configuration reference

A house config is a directory of YAML files that says which displays the house has, what each page shows and when an alert is raised.
To start one, follow [new-house.md](../new-house.md), which copies a small working config and replaces its entities with yours.
This reference then covers every option.

## Files

Each file has its own page here:

| File | Holds | Reference |
|---|---|---|
| `pages/<id>.yaml` | One page: its symbols, lines and labels | [pages.md](pages.md), [symbols.md](symbols.md) |
| `alerts.yaml` | Systems, alerts, and state changes to log | [alerts.md](alerts.md) |
| `displays.yaml` | Each physical display and the pages it shows | [displays.md](displays.md) |
| `defs.yaml` | Named thresholds, maps and conditions, and house-wide settings | [defs.md](defs.md) |

Pages, alerts and defs all read values and test them in the same way, which is described once in [values.md](values.md).
`alerts.yaml` and `defs.yaml` are optional.

`examples/starter/` is the smallest useful config, and `examples/config/` is a complete example house.

## How the pieces fit

A page is a list of **elements**, such as a battery symbol or the line that feeds it.
Each element has **channels**, which are the values it can show or react to, and `bind` connects a channel to a Home Assistant entity.
An element's **status** is normal, caution or warning, and sets its color and line pattern.

```yaml
# pages/power.yaml
title: POWER
elements:
  - id: battery
    type: battery                        # the symbol
    at: [500, 300]                       # its center on a 1000 x 600 canvas
    bind: {level: sensor.battery_soc}    # its 'level' channel reads this entity
    status: {thresholds: {caution_low: 25, warning_low: 10}}
    readouts: [level]                    # print the value beside it
```

**Alerts** are separate from status.
Status shows what the equipment is doing now, while an alert stays lit until someone acknowledges it.
An alert belongs to a **system** such as `GRID`, and it needs no page of its own because every alert is a tile on the alerts page.

## Finding an option

| To | See |
|---|---|
| Convert a unit or flip a sign | [Bindings](values.md#bindings) |
| Show a daily total or a long average | [Statistics](values.md#statistics) |
| Test a value | [Conditions](values.md#conditions) |
| Connect two symbols | [Lines](pages.md#lines) |
| Show flow where nothing measures it | [Flow from a condition](pages.md#flow-from-a-condition) |
| Color an element | [Status](pages.md#status) |
| Repeat a symbol in rows | [Groups](pages.md#groups) |
| Find a symbol's channels, size and ports | [Symbols](symbols.md) |
| Draw equipment that has no symbol | [Glyphs](defs.md#glyphs) |
| Decide how serious an alert is | [Choosing a severity](alerts.md#choosing-a-severity) |
| Stop an alert from flapping | [Hold time and clearing](alerts.md#hold-time-and-clearing) |
| Raise one alert for many sensors | [Alerts with instances](alerts.md#alerts-with-instances) |
| Mark old data as missing | [Stale data](defs.md#stale-data) |
| Add an e-paper panel | [E-paper panels](displays.md#e-paper-panels) |
| Add a color LCD that has no browser | [Color LCDs](displays.md#color-lcds-without-a-browser) |
| Change tile sizes or colors | [Style](defs.md#style) |

## Rules for every file

- **Checking:** `mfdhome check CONFIG` reports every problem with its file, line and location.
  An unknown key is an error that names the closest known key, so a typo never passes silently.

  ```
  pages/electrical.yaml:23: elements[3].bind.voltage: unknown breaker channel 'voltage'; expected: state
  ```

- **On and off:** files are parsed as YAML 1.2, in which `on`, `off`, `yes` and `no` are strings.
  They need no quotes.
- **Ids** start with a letter or `_`, and continue with letters, digits, `_`, `.`, `-` or `&`.
  Display and page ids can't contain `&`.
- **Durations** are written `90s`, `15m`, `1h` or `7d`.
  A bare number is in seconds.
- **Coordinates** are `[x, y]` in canvas units, measured from the top left.
  They are scaled to each display, so a page never uses pixels.
- **Shorthand:** where a key takes a mapping with one main field, a bare string sets that field.
  For example, `name: GRID` means `name: {text: GRID}`.
