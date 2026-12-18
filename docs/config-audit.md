# 0.16 config audit

Proposed changes to the config format before 1.0 freezes it (roadmap,
"0.16 Simpler config"). Nothing here is built yet. Written 2026-12-16
against three configs: a real house (6 pages, 40 alerts), `examples/config`
(7 pages, 35 alerts) and `examples/starter`. "Uses" counts all three.

The tests a key must pass:
1. One way to say each thing.
2. Defaults make a typical element one line.
3. The same word for the same idea everywhere.
4. Little repetition.
5. Every load error names the fix.

Break column: **error** = an old config fails to load, with a message
naming the new form; **look** = it loads but draws slightly differently;
**none** = old configs load unchanged.

## Errors (test 5): done

Checked by loading the starter config with typos.

| # | Today | Proposal | Break |
|---|---|---|---|
| E1 | An unknown key reads `elements[1].flwo: Extra inputs are not permitted` | `unknown key 'flwo' (did you mean 'flow'?)`, suggesting from the model's own keys | none |
| E2 | A bad duration reads `Input should be a valid timedelta, invalid character in hour`; a bad size reads `Input should be a valid tuple` | Plain wording per type: `expected a duration such as 30s, 15m, 1h or 7d`, `expected [width, height]`, `expected [x, y]` | none |
| E3 | Some messages are pydantic's | A test feeds a set of broken configs and fails if any message still starts with pydantic's wording (`Input should be`, `Extra inputs`, `Field required`) | none |

Messages that already name the fix stay as they are: unknown port (lists the
ports), unknown defs name, `casing` → `draw`, `facing` → `mirror`.

## Conditions and status (all files): done

| # | Today | Proposal | Uses | Break |
|---|---|---|---|---|
| C1 | `when: [{use: grid_lost}]` | A bare string in a condition list names a condition: `when: [grid_lost]`, `flow: {when: [main_running]}`. `use:` is removed. | 57 | error |
| C2 | `status: {rules: [{level: caution, when: [...]}]}` | `status: {caution: [...]}`, `warning: [...]`: a `when` list, or `{any: [...]}`. Same as today's rules: the worst match wins, and a `normal` rule never changed anything. `rules:` is removed. | 24 | error |

Before and after, from the house's electrical page:

```yaml
status: {rules: [{level: caution, when: [{use: grid_lost}]}]}
status: {caution: [grid_lost]}
```

## Pages: done

| # | Today | Proposal | Uses | Break |
|---|---|---|---|---|
| P1 | `page: electrical` repeats the file name | The page id is the file name; `page:` is removed | 16 | error |
| P2 | `title:` is drawn nowhere, so every page also has `{id: title, type: text, at: [80, 40], text: ELEC}` | The page draws `title` in one fixed place, top left; a `text` element with id `title` is an error saying to drop it | 16 | error, look (status and log titles move 10 units) |
| P3 | `canvas: {width: 1000, height: 600}` on every page | Defaults to 1000 × 600 | 16 | none |
| P4 | Readouts default to `format: number` | Default `format: auto` from the unit: W or kW → `power`, a data-rate unit → `data_rate`, `%` → `percent`, otherwise `number` | 40 | look (only readouts without `format`) |
| P5 | `abs: true` on line readouts | Line readouts show magnitude by default: the arrow shows direction. `abs: false` keeps the sign; symbol readouts (a battery's power) stay signed. | 13 | look (none of the three configs shows a sign on a line) |
| P6 | `readouts: [{value: rate}]` | A bare string is `{value: ...}`, as `name: GRID` is `{text: GRID}` | — | none |
| P7 | `layout: {grid: {columns: 4, gap: 20, padding: 12}}` | `grid: {columns: 4, gap: 20}` on the group, and `padding` beside it, as on an enclosure | 7 | error |
| P8 | `tile_grid` | Removed: a group of tiles with `frame: none` says the same. No config uses it. | 0 | error |
| P9 | Lines take `route: straight` and `elbow:` | Removed: `via` says both. No config uses either. | 0 | error |
| P10 | A readout's `unit` and a binding's `unit` | The readout's is removed; the binding's also feeds conditions. No config uses it. | 0 | error |
| P11 | Anchors and ports have long aliases (`top-center`, `center-left`, `middle`, …) beside `top`, `left`, `center` | Only the short forms and the four corners. No config uses a long one. | 0 | error |

With P4–P6, the starter's grid line goes from:

```yaml
readouts: [{value: rate, format: power, abs: true}]
```

to `readouts: [rate]`.

## alerts.yaml: done

| # | Today | Proposal | Uses | Break |
|---|---|---|---|---|
| A1 | `systems: {SEC: {label: SEC}, ...}` | A list: `systems: [SEC, LEAK, ...]`. The plate reads the id, which may contain `&` (the house plans `F&G`). No config gives a label that differs from its id. | 20 | error |

`system:` stays on each alert. Nesting alerts under their system would drop
40 `system:` lines but indent the biggest file one more level and move every
alert; not worth it.

## defs.yaml: done

| # | Today | Proposal | Uses | Break |
|---|---|---|---|---|
| D1 | `averaging: {entities: {sensor.x: false}}` | `average: {sensor.x: false}`: the display's word (`average: 5m`), and flat like `bridge_zero` | 1 | error |

## displays.yaml: done

| # | Today | Proposal | Uses | Break |
|---|---|---|---|---|
| S1 | `home` is required, and repeated as the first of `pages` | `home` defaults to the first of `pages`; one of the two is needed | 5 | none |

## Kept, considered

- **`id` on every element:** stable ids keep live displays patching the
  right `<g>` and errors pointing at the right element.
- **`at`:** a symbol's, tile's, node's or text's center; the top-left
  corner of a box sized by `size` or its contents (group, alert log, alert
  panel). One sentence in the reference (0.18), not a change.
- **Repetition across `each` instances** (the same two offline conditions
  per sensor): explicit beats templates.
- **`map` + `default`**, `name: {text, anchor}`, `stale_after`,
  `bridge_zero`, `placeholders`, the condition predicates, glyphs.
- **The `tile` element:** manual tile placement is a settled decision.
- **Scenario files:** test and demo input, not house config; they change
  only where they share the condition forms (C1).

## For 0.18 (docs, not format)

- Tile label length: the starter says 8 characters, the house config 11;
  it is 7 a line.
- `eq: "on"` and `eq: off` both appear. YAML 1.2 needs no quotes; pick one
  form for every example.

## Order and upgrade

1. **Errors** (E1–E3) first, so every break after them fails well.
2. **Conditions and status** (C1, C2): all files.
3. **Pages** (P1–P11).
4. **alerts.yaml, defs.yaml, displays.yaml** (A1, D1, S1).

One 0.16.0 release once all four are in, so a house upgrades once.
`docs/upgrading.md` gets a before/after per break. No rewrite tool: every
break is a load error naming the fix, and there are few installs. The house
config's changes (about 80 lines, half of them C1) are pushed before the
add-on update, as for 0.15.0.
