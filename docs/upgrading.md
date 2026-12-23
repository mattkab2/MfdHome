# Upgrading a house config

This page lists what to change in a house config for each release that breaks the format, newest first.
Work through every release after the one you have.

A config in the old format fails to load, with an error that usually names the new form.
Run `mfdhome check` from the new release to find each place.
Push the changed config before you update the add-on, since the running add-on keeps serving the previous config until then.

## 0.17

### `severity_dots` is per kind of tile

`style: {severity_dots: false}` is now `dots` on each kind of alert tile:

```yaml
# before
style: {severity_dots: false}
# after
style: {tiles: {panel: {dots: false}, band: {dots: false}}}
```

## 0.16

### Named conditions are bare names

A condition from defs is now written as its name, wherever conditions go:

```yaml
# before
when: [{use: grid_lost}, {entity: sensor.soc, lt: 70}]
flow: {when: [{use: main_running}]}
# after
when: [grid_lost, {entity: sensor.soc, lt: 70}]
flow: {when: [main_running]}
```

### Status levels replace `rules`

```yaml
# before
status:
  rules:
    - {level: caution, when: [{use: grid_lost}]}
    - level: warning
      any: [{channel: state, eq: tripped}, {channel: state, eq: off}]
# after
status:
  caution: [grid_lost]
  warning: {any: [{channel: state, eq: tripped}, {channel: state, eq: off}]}
```

Two rules at the same level become one `{any: [...]}`, in which each old `when` list is an `all` item.
Drop any `level: normal` rule, because it never had an effect.

### Pages

```yaml
# before: pages/electrical.yaml
page: electrical
title: Electrical
canvas: {width: 1000, height: 600}
elements:
  - {id: title, type: text, at: [80, 40], text: ELEC}
  - id: array
    type: group
    layout: {grid: {columns: 6, gap: 8, padding: 10}}
    ...
# after
title: ELEC
elements:
  - id: array
    type: group
    grid: {columns: 6, gap: 8}
    padding: 10
    ...
```

- The page id is now the file name, so drop `page:`. Rename the file if they differ.
- The page now draws its own `title`. Move the title element's text there, and drop the element.
- A group's `layout: {grid: ...}` is now `grid`, with `padding` beside it.
- `canvas` can be dropped if it is 1000 x 600, and `padding` if it is 12, because those are the defaults.

### Removed keys

| Before | After |
|---|---|
| `type: tile_grid` with `columns`, `gap`, `tiles` | a group with `frame: none`, `padding: 0`, `grid: {columns, gap}`, `item_defaults: {type: tile}` and `items: [{system: GRID}, ...]` |
| a line's `elbow` or `route: straight` | `via` bends |
| a readout's `unit`, a gauge's or radon's `unit` param | `unit` on the binding: `bind: {value: {entity: ..., unit: kPa}}` |
| `top-center`, `bottom-center`, `center-left`, `center-right`, `middle` (anchors and ports) | `top`, `bottom`, `left`, `right`, `center` |

### Readouts

Two defaults changed, which can change what a page shows:

- `format` is now `auto`, which picks `power`, `data_rate` or `percent` from the unit. A data rate with no unit still needs `format: data_rate`.
- On a line, `abs` is now true. Add `abs: false` where the sign matters.

You can drop `format` and `abs` where they match the defaults, and shorten `{value: rate}` to `rate`.

### alerts.yaml, defs.yaml, displays.yaml

```yaml
# before
systems:
  SEC: {label: SEC}
  LEAK: {label: LEAK}
averaging:                 # defs.yaml
  entities: {sensor.soc: false}
displays:
  tablet: {theme: lcd, size: [1280, 800], home: status, pages: [status, power]}
# after
systems: [SEC, LEAK]
average: {sensor.soc: false}
displays:
  tablet: {theme: lcd, size: [1280, 800], pages: [status, power]}
```

- A plate now shows its system's id. If a label differed, rename the system wherever it is used. An id can contain `&`.
- `home` can be dropped when it is the first of `pages`.

## 0.15

### `mirror` replaces `facing` on outlets

```yaml
# before
params: {label: HB, facing: left}
# after
params: {label: HB, mirror: true}
```

## 0.13

### Tile labels hold 7 characters

A line of a tile label holds 7 characters, down from 8 in 0.11 and 0.12, and 11 before that.
A label with a space wraps onto a second line, so only a longer word is an error.
Give such an alert a shorter `short`:

```yaml
# before
short: HUMIDITY
# after
short: HUMID
```

## 0.10

### Humidifier ports

A humidifier's `duct` port is now `in`, and it has an `out` port as well:

```yaml
# before
to: humidifier.duct
# after
to: humidifier.in
```
