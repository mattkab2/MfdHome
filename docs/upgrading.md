# Upgrading a house config

What to change in a house config for each release that breaks the format.
An old config fails to load with an error naming the new form, and the
server keeps serving the last config that loaded, so push the changed
config before updating the add-on (`docs/releasing.md`).

## 0.17

### `severity_dots` is per kind of tile

`style: {severity_dots: false}` is now `dots` on each kind of alert tile
(it never reached the server before: tiles kept their dots):

```yaml
# before
style: {severity_dots: false}
# after
style: {tiles: {panel: {dots: false}, band: {dots: false}}}
```

## 0.16

### Named conditions are bare names

Wherever conditions go (`when`, `any`, `all`, `clear`, `flow`, levels,
links, defs), a condition from defs is its name:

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

Two rules at the same level become one `{any: [...]}`, each old `when`
list an `all:` item in it. A `level: normal` rule never changed anything:
drop it.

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

- The page id is the file name: drop `page:` (rename the file if they differ).
- The page draws its `title` at (80, 40): put the title element's text in
  `title:` and drop the element.
- Drop `canvas` if it is 1000 × 600.
- A group's `padding` default is 12: drop it if it was 12.

### Removed keys

| Before | After |
|---|---|
| `type: tile_grid` with `columns`, `gap`, `tiles` | a group with `frame: none`, `padding: 0`, `grid: {columns, gap}`, `item_defaults: {type: tile}` and `items: [{system: GRID}, ...]` |
| a line's `elbow` or `route: straight` | `via` bends |
| a readout's `unit`, a gauge's or radon's `unit` param | `unit` on the binding: `bind: {value: {entity: ..., unit: kPa}}` |
| `top-center`, `bottom-center`, `center-left`, `center-right`, `middle` (anchors and ports) | `top`, `bottom`, `left`, `right`, `center` |

### Optional: readouts

Not required, but shorter: `format: power`, `data_rate` or `percent` can
usually go (the default `auto` picks it from the unit), as can `abs: true`
on a line, and `{value: rate}` alone is `rate`. A readout of a data rate with
no unit needs `format: data_rate` still (it assumes Mbit/s).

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

- A plate reads its system's id. If a label differed, rename the system:
  its id may contain `&`, and every `system:` and `systems:` naming it
  changes too.
- `home` may stay; drop it when it is the first of `pages`.
