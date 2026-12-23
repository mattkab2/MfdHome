# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project overview

`mfdhome` is a Python library for building **multifunction-display (MFD) style
"house status" pages** for a Home Assistant (HA) smart home. Pages are stylized
instrumentation-and-control (I&C) schematics (think P&ID / avionics MFD), not
standard HA dashboards. Examples: an Electrical page (solar → battery → loads ↔
grid), a Water page (main → shutoff valve → branches, leak sensors), a Network
page (WAN → router → switches → APs), and a Status/annunciator page.

The core idea is **author once, render many**: a page is defined once and
rendered to several display targets with different themes and constraints:

| Target | Theme | Hardware | Rendering | Constraints |
|---|---|---|---|---|
| `tablet` | `lcd` | Rugged Android tablet (workshop), kiosk browser | Live SVG/HTML, interactive | Touch targets ≥ 48px, glove-friendly |
| `mirror` | `mirror` | Two-way mirror over a monitor, kiosk browser | Live SVG/HTML | **Pure black background**, thin bright lines, no large light areas |
| `eink` | `eink_mono` / `eink_gray` / `eink_color` | e-paper panel (main floor): a Seeed reTerminal E1003 (10.3", 1872×1404, 16 grays) on ESPHome | Server-side snapshot → PNG fetched by the device | No animation, limited palette (1-bit / grays / 6-color), redrawn every few minutes, bezel buttons for page select |

House content (which sensors exist, where systems physically are) changes often,
so **page definitions are data, separate from library code**.

## Architecture

```
src/mfdhome/
  model/       # Page, Element, Binding, Alert dataclasses (pure data, no I/O)
  conditions/  # Pure condition logic (DNF rules, evaluation, thresholds/map
               # shorthands), shared by element status and alerts
  symbols/     # I&C symbol primitives, each returning SVG fragments: electrical
               # (breaker, transfer, battery, panel, meter, combiner), water
               # (valve, fittings, vessels, water_heater, outlet), hvac
               # (air handler/furnace, condenser, damper, thermostat), network
               # (router, switch, access point, host, radio), sensor
               # (sensor, gauge, radon), equipment (generator, EV charger,
               # humidifier, appliance),
               # floorplan (rooms, walls, stairs, openings, alarm panel), line,
               # tile; glyph.py draws user-defined glyphs (defs.yaml).
               # registry.py declares each type's channels, box, ports and
               # params; geometry.py gives element boxes and port points;
               # format.py formats readings.
  layout/      # Positioning helpers: anchors, polyline geometry, grids
               # (adaptive group layouts later)
  themes/      # Gruvbox palette and built-in themes (lcd, mirror, eink_mono,
               # eink_gray, eink_color):
               # palette, stroke weights, tile fill, attention style, fonts
  render/      # Pure render functions: (page, state, theme, target) -> SVG string;
               # resolve.py resolves status/derived channels bottom-up through
               # groups. log.py builds and draws the alert log; annunciator.py
               # lays out alert tiles under system plates. panels.py
               # (e-paper panel profiles) and raster.py (SVG ->
               # PNG via resvg, quantized to the panel palette)
  sources/     # State providers: HA websocket client (ha.py), JSON fixtures,
               # scripted scenarios (scenario.py), staleness marking, and
               # time-averaging for slow displays (averaging.py)
  mfd/         # MFD behavior: alert latching, hold times, house-wide
               # acknowledgement and attention order (pure, caller supplies the
               # clock); history events (history.py); page selection per
               # display and what each key does per page (keys.py)
  server/      # Live runtime (alert loop, persisted board and history, page
               # selection, log paging) and
               # the aiohttp display server (HTML shell + WebSocket frames,
               # static/client.js), and PNG/QOI snapshots + key presses for e-paper
               # displays (images.py). addon.py runs it as a Home Assistant
               # add-on: options, the house config from git, data in /data.
  fonts/       # Bundled DejaVu Sans Mono (with its license), used by rasterization
  simulate.py  # A scenario through the runtime on a simulated clock (`play`),
               # with expectations (`mfdhome simulate`)
  record.py    # A played scenario as each display's PNG frames and a GIF
               # (`mfdhome record`)
  cli.py       # `mfdhome check | alerts | dump-states | simulate | record | render |
               # serve | relay | addon`
               # (see docs/running.md)
  config/      # Loading + validating page definition files (YAML, see
               # docs/page-schema.md). pydantic stays inside this package;
               # messages.py words its errors (suggestions, plain types).
tests/
  fixtures/    # Recorded and synthetic HA state snapshots (JSON) and a test
               # config/ directory
  snapshots/   # Expected SVG/PNG output for snapshot tests
addon/         # The Home Assistant add-on (manifest, Dockerfile building the
               # v<version> tag on the device, DOCS.md); repository.yaml at the
               # root makes this repo its add-on repository. The root Dockerfile
               # (and docker/install.sh, shared) builds a standalone image.
examples/
  demo/        # 'serve --demo': the example house's buttons and stories
  starter/     # Minimal config a new house copies (docs/new-house.md), with
               # states.json to run it offline; tests keep it fully bound
  config/      # Example config: defs, alerts, displays, pages (status,
               # electrical, water, hvac, security, network, log). Do not
               # hardcode house specifics in src/
  scenarios/   # A quiet example house and looping scenarios for
               # 'serve --scenario' (grid outage, water leak, break-in,
               # network outage, spiky loads)
  ha/          # Home Assistant package routing mfdhome_alert events to a
               # phone (notify.yaml)
  esphome/     # ESPHome config for the E1003 panel and mfd_framebuffer.h
               # (QOI decoded straight into the it8951 framebuffer; built
               # and tested on the host by tests/test_esphome_decoder.py)
```

### Core rules

1. **Rendering is pure.** Render functions take a page definition, a state
   snapshot (plain dict of entity_id → state/attributes), a theme, and a target,
   and return SVG. No network calls, no clock reads, no randomness inside render
   code. This keeps output deterministic and snapshot-testable.
2. **HA access lives only in `sources/`.** Everything else works on state
   snapshots. Never import the HA client from `render/`, `symbols/`, or `model/`.
3. **Bindings are declarative.** A page element binds to HA entities and maps
   state to visual properties (color, flow arrow on/off, rotation,
   text). Prefer adding a new binding type over writing ad-hoc logic in a page.
4. **Themes, not conditionals.** Target differences (colors, stroke widths,
   animation allowed, palette size) belong in theme/target objects, not
   `if target == "eink"` branches scattered through render code.
5. **Missing or unavailable entities must render gracefully** (dotted / gray
   "no data" state), never crash. New sensors get added over time; stale configs
   are normal.
6. **Shared visual language across all targets,** from the Gruvbox palette:
   aqua `#8ec07c` = normal, yellow `#fabd2f` = caution, red `#fb4934` = warning,
   blue `#83a598` = flow/active/advisory, gray `#928374` + dotted = unavailable
   (on every element: lines, symbol outlines, tiles).
   Keep symbol shapes identical across themes; palette, stroke weights, tile
   fill and attention style vary by theme. Never rely on color alone where a
   palette can't show it: symbols carry severity in weight and fill on
   monochrome themes, and **lines carry it in pattern on every theme** (solid =
   normal, solid core = flowing, dashed core = caution, hatched = warning,
   dotted = unavailable).
   Patterns are therefore reserved for status: group frames can't use them,
   and lines have no weights or dash styles of their own (`draw` sets only
   their shape: cased, plain or wavy).

### MFD behavior

- **Pages are selected, never auto-cycled.** Each display has a home page and a
  list of selectable pages; the viewer picks one with hardware buttons or with
  touchscreen soft keys drawn as stylized bezel buttons around the page (MFD
  style). The display stays on the selected page until changed.
- Alerts have severity (`advisory`, `caution`, `warning`) and belong to a
  system (one annunciator tile each). Defined in `alerts.yaml`.
- Cautions and warnings **latch**: they stay until acknowledged, even after
  their condition clears ("cleared, unacknowledged" is its own visible state).
  Advisories clear on their own.
- **One acknowledgement counts for the whole house** (one shared alert board);
  record who acknowledged and when.
- **No preemption (for now):** alerts never switch a display's page. While any
  caution/warning is unacknowledged, the annunciator banner shows over the
  current page (bottom of the canvas; keep the bottom 40 units of pages
  clear), naming the most urgent one: warning before caution, life-safety
  alerts (`life_safety: true`: smoke, CO, gas, a triggered alarm) first within
  a severity, active before cleared, most recently raised first. Once all
  are acknowledged, the banner is quiet (outlined, no cue) and names the
  most urgent still-active caution/warning of a system the page doesn't show
  (not in its band or alert panel).
- Unacknowledged cue by display type: LCD/LED panels flash (≤ 1 Hz), the mirror
  pulses slowly, e-ink draws a static outline ring. A browser display may
  choose the other (`attention: flash | pulse`, 0.17.2).
- The Status/annunciator page is the default/home page.
- A mirror is configured to one page and not normally changed: it has no page
  selection.

## Tooling and commands

Python packaging uses **Poetry**. Always run tools through Poetry.

```bash
poetry install                      # install deps (including dev group)
poetry run pytest                   # run tests
poetry run pytest --snapshot-update # update SVG snapshots (only when output change is intended)
poetry run ruff check .             # lint
poetry run ruff format .            # format
poetry run mypy src                 # type check
poetry run mfdhome check examples/config   # validate a config directory
```

Running the live server is described in `docs/running.md`.

Before considering a task done: tests pass, ruff is clean, mypy is clean.

- Target Python 3.14+.
- Add dependencies with `poetry add <pkg>` (or `poetry add --group dev <pkg>` for
  dev tools). Do not edit dependency lists in `pyproject.toml` by hand, and do not
  use pip directly.
- Keep runtime dependencies minimal and justified. Ask before adding a new
  runtime dependency.

## Code conventions

- Full type hints everywhere; mypy strict-ish. Prefer dataclasses (frozen where
  practical) or pydantic models for config validation.
- SVG is generated as text/structured elements in Python; do not depend on a
  browser to produce SVG. Rasterization for e-ink may use a dedicated library.
- Coordinates: define pages on a logical canvas and scale to target resolution;
  do not hardcode device pixel sizes in page definitions.
- Docstrings on public API. Small, composable functions.
- Logging via the `logging` module, no prints in library code.

## Testing

- Use recorded state fixtures in `tests/fixtures/` instead of a live HA.
- Snapshot-test rendered SVG per page × target. When a snapshot changes, explain
  why in the summary of your work.
- Test edge cases: unavailable entities, missing attributes, extreme values
  (negative grid power = export), alert attention ordering.
- E-ink rendering tests should assert palette compliance (no colors outside the
  panel palette after quantization).

## Secrets and environment

- HA connection uses `HA_URL` and `HA_TOKEN` (long-lived access token) from the
  environment or a local `.env` file.
- **Never commit `.env`, tokens, or real network details.** Never print tokens in
  logs or test output.
- Do not read `.env` contents; reference the variable names only.

## Working style

- For anything larger than a small fix, propose a plan first and wait for
  approval.
- Keep changes focused; one concern per commit, with clear commit messages.
- When a design decision is not yet settled (see below), ask rather than choose
  silently.

## Settled decisions

- **Page definitions are YAML** (parsed as YAML 1.2 by ruamel.yaml, so `on`/`off`
  stay strings), validated with pydantic. Format reference: `docs/page-schema.md`.
- Elements are placed at absolute x/y on a logical canvas. Symbols have a fixed
  size. Text attaches to elements via nine named anchors (`top`, `left`,
  `top-left`, ...; the long `top-center` forms went in 0.16).
- **A page's id is its file name and it draws its `title`** at (80, 40)
  (0.16); the canvas defaults to 1000 x 600. Readouts default to
  `format: auto` (by unit) and, on lines, to `abs: true`.
- Elements bind entities to named channels declared by the symbol registry.
  Status rules are in disjunctive normal form (OR of AND-groups) and may refer
  to any entity, not just the element's own channels. Since 0.16 a status
  has `caution:`/`warning:` lists (or `{any: [...]}`), and a bare string in
  a condition list names a condition from defs (`use:` is gone).
- **Systems are a list of ids** (0.16); a plate reads its id, so ids may
  contain `&` (not display ids: they are in URLs). A display's `home`
  defaults to the first of its `pages`.
- **Held conditions** (0.16.1): `for:` on a defs named condition (`{on,
  off}` or one duration). The runtime steps them (`conditions.hold`, pure,
  its clock) and puts each shown value in the snapshot under
  `mfdhome.held:<name>`, read by a `HeldRef`; render stays pure. House-wide
  (defs.yaml), entity-only, on live readings; the server and `simulate`
  wake at `Runtime.next_change()`.
- **House style** (0.17): `style:` in defs.yaml builds a `model.style.Style`
  (tiles, gaps, keys, themes in the house's colors) passed to `render_page`,
  `render_element` and `touch_map`, so drawing and touch zones agree;
  system tiles carry theirs on the `TileElement`. Defaults are the old
  constants. A system plate is a key wide; the bottom strip is the key
  height. Roles that differ in a built-in theme stay distinct; the mirror's
  background stays black. `check` warns about elements in the strip and a
  banner under 200 wide. Label scales and the hatch angle stay constants
  until asked for. Look themes up through `Config.theme(display_id)`.
- **A binding from a condition** (0.16.2): `bind: {x: {when: [...]}}` (or
  `any`) is a `ConditionBinding`, read `on`/`off` by `EvalContext` (no data
  when every value it reads is missing); entities only, so no channel
  cycles. Furnaces and air handlers take a `blower` channel that runs the
  fan in place of `action` when bound (`SymbolInput.bound`).

- **Colors come from Gruvbox.** Aqua replaces Gruvbox green for "normal"
  because green and yellow are nearly indistinguishable under color-vision
  deficiency; orange is unused for the same reason. The mirror keeps a pure
  black background; the LCD theme uses Gruvbox `bg0_h`.
- **Alerts live in `alerts.yaml`** (systems + alerts), using the same condition
  format as status rules but entity references only.
- **Annunciator tiles have a fixed size** (108 x 48, 0.13) and are positioned
  manually or in a frameless group. Manual placement must always remain possible.
  Alert tiles carry **severity dots** down the left: one for each severity
  the alert can show (levels, or its severity, plus one step with
  `escalate`; 0.14.4), each in its severity's slot (advisory bottom,
  caution middle, warning top, 0.13.1), filled up to the one shown; dark in
  the dim color and a cleared tile reads **CLR rotated in a right-hand
  column**; system tiles have no dots. Labels are centered, **7 characters
  a line**, an alert without `each` wrapping at a space onto a second line
  (checked at load). The alert panel's, the band's and system tiles each
  have a `TileStyle` (width, dots, CLR column or corner, chars), set by the
  house's `style: tiles` (0.17).
- **Every alert is a tile** reading its `short` label, grouped under a
  **system plate**: a
  soft-key-sized chamfered plate naming the system in the theme's plate
  color (`#444` on `eink_gray`, fg4 on the LCD), with no status of its own.
  Dark alerts are shown (what's monitored). The `alert_panel` element (the
  alerts page) frames each system's tiles in the plate color, plate on the
  frame's top line, in columns; it grows to the bottom strip on taller
  displays; it keeps six columns of 140-wide frames (120-unit slots, the
  tiles centered). When tiles don't fit, dark ones give way first and lit
  ones are counted on a `+N` tile, never dropped.
- **Parameterized alerts** (`each:` instances, by entity or with their own
  condition) are expanded at load into one plain alert per instance
  (`leak.bsm`: own latch, one ACK each, own log rows), sharing one tile:
  dark it reads the alert's `short`, lit it becomes a tile per lit instance
  (`LEAK BSM`; on two lines, `LEAK` over `BSM`, for every instance when any
  instance's label, level shorts included, is over 7 characters). An
  instance may set its own `severity` and `for:` (0.14). The runtime knows
  nothing of instances. **Placeholders** (entities used before HA has them)
  are one list in `defs.yaml`, not a flag on each use.
- **Severity lives on the board** (0.6): an alert is raised at a level
  (`levels`: one condition per severity; `escalate: 30m` shows an advisory
  or caution one step up once active that long). Rising escalates: a new
  ACK and an ESCALATED event; the highest severity shows until
  acknowledged, then it follows its level down silently. **Advisories may
  escalate** (0.13, reversing 0.6): one alert follows one thing from
  information to attention (radon above 2.7, a caution at 4); while it
  shows an advisory it behaves as one (no ACK, START/END). A warning
  never escalates. `for:`
  holds every change, escalation included. States and history events store
  a severity only where it differs from the definition's; every reader goes
  through `mfd.alerts.shown`. `clear:` keeps an active alert raised until it
  holds. `links:` (conditions) that an alert `requires` freeze it while down
  (left out of evaluation and holds; tiles keep their last look); a link's
  loss is an ordinary alert. Time of day comes from Home Assistant (Schedule
  helpers), not the library.
- **Battery power: negative = discharging**, positive = charging.
- **Whole-home backup topology:** a grid-isolating `transfer_switch` (ATS)
  sits between the main breaker and the backup bus; battery, solar and the load
  panel are on the house side. Islanding shows on the ATS as caution; the grid
  loss itself is a warning on the GRID system.
- **Connections route with at most one elbow**, following port directions,
  unless `via` gives bends explicitly. **A flowing cased line has a solid
  core**, using the same threshold as its flow arrow; a blank (hollow) core
  means no flow. **Flow can also come from a condition** (`flow: {when:
  ...}`) for lines with nothing to measure, such as ducts driven by a
  thermostat's action, and **flow from a rate can be gated** (`flow:
  {while: ...}`), so a feeder shows none while its relay is open, whatever
  an averaged reading says. **The flow arrow is a harpoon beside the line**, set off
  from its edge (never over the core), level with the first readout on the
  opposite side, never wrapping a bend. **Two-way lines** (`rate_back`:
  upload beside download, export beside import) get one harpoon per
  direction, one on each side, each under its own readout; not a separate
  line type.
- **Lines attach to elements** by `element.port` (edge/corner ports named like
  anchors, plus type-specific ports such as a breaker's `in`/`out`) or to
  `node` elements; nodes with 3+ attached lines get a junction dot (a ring
  in the no-data color when every line there has no data). Endpoints
  resolve at load time. A cased line with no data draws its walls as two
  rows of square dots, not round dots across the pipe. **Port offsets**
  (0.15): `ports: {left: {offset: 12}}` on a symbol or group slides an
  edge or directed named port along its edge, in canvas axes (+ right or
  down, mirrored symbols too); `find_port` applies it and the loader checks
  it stays on the box. Corners and group items take none.
- **Lines are hollow pipes by default**; a line's `draw` is `cased`
  (default), `plain` (sensing and minor connections) or `wavy` (a stroke
  along a sine wave, for radio links). `draw` is shape only, never a stroke
  pattern: there are no line weights or dash styles, widths come from the
  theme, so every pipe is the same width, and color and pattern always
  carry status (patterns follow a wavy line's wave; in warning it becomes a
  hatched wavy pipe). `casing:` is a load error naming `draw`.
- **Groups** contain items (symbols, tiles, nested groups) laid out by a grid;
  items have no connections of their own and connect through the group's
  ports. Item ids are scoped paths (`array.p3`); repetition is explicit
  (`item_defaults` + listed `items`); connecting to an item is a load error.
  Groups derive channels (`sum`/`min`/`max`/`count`) and default to their
  items' worst caution/warning, unavailable only when every item is.
  Elements can bind
  to another element's channel (`array.power`), without chains.
- **Enclosures** frame elements sharing a cabinet (a battery gateway's grid
  relay and smart-circuit relays): members stay top-level elements with their
  own places and connections; the frame is sized to them at load time, is
  in the structure color while normal, and takes their worst status. Load panels have a port per
  breaker (`l1`-`l4`, `r1`-`r4`).
- **Frames and lines:** group frames draw over every line (a duct passes
  under a floor's frame, between its gauges) and enclosure frames beneath
  the pipes entering the cabinet; `over_lines` switches either.
- **`mirror: true`** (0.15) reverses every symbol whose sides differ
  (`registry.mirrorable`, one table): two-terminal symbols along their
  conductor (right to left, or bottom to top when vertical), the rest left
  to right. Ports and box always follow; the glyph flips by an SVG matrix
  unless it is symmetric or carries text (meters, tank, HVAC cabinets keep
  theirs); the `router` and `outlet` lay themselves out mirrored, so their
  text stays upright. Symbols with matching sides reject it. Replaces the
  outlet's `facing: left`.
- **User-defined glyphs** (0.15) live in `defs.yaml` only and are used by
  name as a `type`. One spec per glyph (`registry.glyph_spec`, cached)
  carries the definition in the element's `params["glyph"]`; every lookup
  goes through `symbol_spec(type, params)`, so render stays pure and the
  registry global. Shapes are in the glyph's own box (canvas units); color,
  weight (on `outline` shapes) and no-data dots come from status, never
  from the glyph. No `mirror` on glyphs yet.

- **Server stack: aiohttp** for both the HA websocket client and the display
  server (one runtime dependency). **Displays get live updates over a
  WebSocket**, which also carries acknowledgements back; the client patches
  changed top-level `<g id>` groups rather than replacing the page.
- **The real house config lives in a separate private repo**; the server is
  pointed at it with a path argument or `MFD_CONFIG`. Only generic examples
  live here.
- **Deployment: a Home Assistant add-on** on the owner's HA OS (Raspberry
  Pi 5), built from a container image that also runs on its own.
- **Live runtime:** HA states arrive over HA's websocket API; bindings can
  `scale` values and set a `unit`; entities unreported for longer than
  `stale_after` count as unavailable (websocket events carry changes only,
  so a device's steady values share a stale `group` with one that changes).
  The alert board persists as JSON.
  `displays.yaml` gives each display a theme, size, home page and selectable
  pages. Browsers receive only rendered SVG; an optional `MFD_DISPLAY_TOKEN`
  gates display URLs.
- **E-paper rendering:** resvg (resvg-py) rasterizes with only the bundled
  font, then Pillow quantizes to the panel profile (`mono`, `gray4`,
  `gray16`, `spectra6`) by exact nearest color, never dithered, and writes an
  indexed PNG. Panels without intermediate tones render without
  antialiasing. A display's `panel` in `displays.yaml` makes it an e-paper
  display; its theme may only draw colors the panel shows (checked at load;
  on a panel with intermediate grays any gray is fine: it snaps to a
  neighboring one).
  `eink_color` draws the Gruvbox roles in the Spectra 6 inks (no gray ink:
  unavailable is black dotted; yellow never carries text). All displays
  are landscape.
- **E-paper delivery:** the device polls `GET /display/<id>.png` or
  `.qoi` often (ETag / 304 when unchanged; QOI because ESPHome decodes it
  twice as fast as PNG, with an encoder that handles runs at once) and
  presses keys with `POST /display/<id>/key/<key>`; **touches**
  (`POST /display/<id>/touch/<x>/<y>`, panel pixels, 0.11) acknowledge the
  tile or banner under them on the image last served: each image keeps the
  touch zones `render.zones.touch_map` gives from the same layout
  (`band_layout`, `alert_panel_layout`, `banner_area`). **The server paces
  redraws:** it keeps serving the same image until the display's `refresh` passes or something besides
  measurements changes (alerts, acknowledgements, keys, connection:
  `Runtime.signature`), so alerts reach the panel within a poll while it
  redraws rarely. The device is a Seeed reTerminal E1003 (ESPHome,
  `online_image`); the routes suit a Pi Zero too. The "as of" stamp in the
  bottom strip shows when content last changed (as seen at a render), so
  unchanged pages don't redraw; the device marks failed fetches itself.
  Panels are rendered only when fetched, plus **the pages their keys would
  open, rendered ahead** after each new image (used while the signature
  matches and within `refresh`), so a key press is answered at once. The
  current page is rendered ahead with its lock toggled, from the same readings
  and stamp, so LOCK changes only its key; the device refreshes only the area
  an image changes (0.17.3).
  **The device side** (`examples/esphome/`) skips `online_image`: it reads
  each page in one go and decodes the QOI straight into the it8951
  framebuffer, with Wi-Fi receive buffers sized for a page (a key press
  reaches the panel in about 0.5 s).
- **Taller displays** (a 4:3 panel for 5:3 pages) grow the canvas: the page
  keeps the top, the bottom strip moves to the display's bottom, and an
  annunciator band fills the space between: the alerts of the page's own
  systems (`annunciator:` in the page, most relevant first), a plate and
  its tiles per row (eight slots 14 apart; two rows on the E1003). **The
  band sorts** each system's tiles (lit first, worst first; dark in
  alerts.yaml order), unlike the alert panel's fixed order; a long system
  wraps only into rows no later system needs, so dark tiles give way and
  lit ones are counted (`+N`), never a later system's row.
  `eink_gray` is `eink_mono` with structure and no data in dark gray and dim
  in light gray, for 4- and 16-gray panels.
- **Averaging for slow displays:** a display's `average` window (panels:
  their `refresh`, default 5m; browser displays live unless set) shows each
  measurement as its time-weighted mean over the window ending now, from a
  short in-memory sample buffer, not from extra HA sensors. Only
  `state_class: measurement` is averaged (overrides under `average` in
  defs.yaml); totals, text states and attributes stay live, as does an
  entity with no data now. Status rules judge the averaged values; alerts
  always judge live readings. The stamp reads `AVG 5M` over `AS OF 14:05`.
- **Soft keys** share the bottom 40-unit strip with the banner (no page
  space lost). **Keys are positions 1-4** (like bezel buttons; soft keys,
  the WebSocket and the e-paper key route all send positions) and
  `mfd.keys` decides their action per page: 1 = PREV and 4 = NEXT always;
  the middle two are ALERTS/LOCK, **ACK/LOCK on the display's alerts page**
  (acknowledges the banner's alert, so hardware buttons can acknowledge),
  and **PG UP/PG DN on a page with an alert log**. PREV/NEXT wrap through
  `pages`; ALERTS (and ACK) light while a caution/warning is
  unacknowledged; LOCK is a tap toggle with no auto-relock, enforced by the
  server, in memory (displays start unlocked; a locked display can't change
  pages, so the lock can't get stuck). Keys are always shown on displays
  with more than one page and never on single-page ones (the mirror).
- **Alert history** records only changes (raise, clear, acknowledge, and
  Home Assistant connection lost/restored) to `var/history.jsonl`, kept 14
  days by default. **Alerts are frozen while Home Assistant is
  disconnected.** Each alert change (raise, escalate, clear, acknowledge) is
  also fired in Home Assistant as an `mfdhome_alert` event (0.13.2), queued
  while disconnected; **notifications are routed by HA automations, never
  by mfdhome** (`examples/ha/notify.yaml`). Alerts may have a **`for:` hold time** (must hold that
  long to raise, and stop holding that long to clear).
- **Add-on:** this repository is its own add-on repository (public on
  GitHub; the house config stays in its private repo). The Supervisor builds
  `addon/Dockerfile` on the device from the release tagged `v<version>`
  (bump `addon/config.yaml` and tag together), on HA's Python 3.14 Alpine
  base. `mfdhome addon` clones or resets the config repo into
  `/config/house` with a read-only deploy key on start and every
  `config_poll` (an existing checkout follows a changed `config_repo`;
  a failed pull serves the last copy, warning once per outage), and keeps the board and history in `/data`
  (in HA backups). It connects through the Supervisor (`SUPERVISOR_TOKEN`,
  `ws://supervisor/core/websocket`); explicit `HA_URL`/`HA_TOKEN` win. The
  command runs under `with-contenv`: the base image's s6 init hides the
  container's environment otherwise.
- **Live config reload:** the server reloads the config when its files
  change and hold still for one 30 s check (add-on: after a pull). Board,
  history, holds, samples, pages and locks carry over for what's still
  defined; browsers get a `reload` message; the config version is part of
  `Runtime.signature`. A config that fails to load is only logged; the old
  one keeps serving. **At startup** (0.11) a bad config (or a failed first
  clone) doesn't stop the server either: a stand-in config
  (`stand_in_config`, `Config.problem`) shows a CONFIG ERROR page on each
  display in `displays.yaml` until a config loads, with the board frozen.
  The server exits only for a port in use or bad arguments; `check` and
  `render` still fail.
- **Offline development:** `serve --states FILE` and `serve --scenario FILE`
  run everything without Home Assistant; synthetic fixtures follow
  `docs/entities.md` until the real-house check. **`simulate`** (0.14.1)
  drives the server's `Runtime` on a simulated clock (the 30 s tick, every
  step and expectation), once, until holds and escalations settle; readings
  don't age (report times are dropped). Scenario `expect:` entries make it
  a test; the example scenarios carry them. **Demos** (0.14.1): a
  `ScenarioSource` owns the clock (`--speed`, `advance:` jumps it on; it
  never runs backwards, even on RESET), applies `ack:` steps after their
  states, and sets `Runtime.caption` (a strip across the top, part of the
  signature). Its `actions:` are buttons on `/demo` (no `loop` then);
  `serve --demo` is `examples/config` + `examples/demo/demo.yaml`.
  `--freeze` starts a scenario from HA's states now; `mfdhome relay`
  forwards a port (the add-on over a VPN). **Only the add-on fires
  `mfdhome_alert` events** (`--events`), so a second server never notifies.
- **Media are told apart by service tags** on lines (`CW`, `HW`, `GAS`,
  `SA`, `RA`); color and pattern stay reserved for status. Numeric
  comparisons may compare against another value plus an offset (a room
  against its setpoint).
- **Floorplans** are rooms, walls and `stairs` (polygons/polylines in page
  YAML, in the theme's structure color) plus `opening` symbols for doors,
  windows and overhead (garage) doors on contact sensors, turned by `angle`
  on diagonal walls, and an `alarm_panel` badge. Displays never arm,
  disarm or silence anything.
- **Life-safety alerts** (`life_safety: true`) are named first within their
  severity; on the annunciator their systems (FIRE, GAS, SEC, LEAK) come
  first. **Logged entities** (`log:` in alerts.yaml, e.g. arming) appear in
  the alert log as information rows. Severities follow the guide in
  `docs/page-schema.md` ("Choosing a severity").
- **Network page:** UniFi devices from Home Assistant's UniFi integration
  (`router`, `network_switch`, `access_point`, `host` symbols sharing a
  named state map, `maps` in defs; the gateway breaks out its LAN ports,
  one line per device) and a MeshCore LoRa link from meshcore-ha
  (`radio` symbols; companion on USB). Links bind a `state` channel (the far
  device's state, a repeater's reachability); a radio link is drawn
  `wavy`, with no tag. Measured links are two-way (RX download, TX upload),
  with `data_rate` readouts. **One fault, one
  alert:** devices behind a dead switch, or all of them when the UniFi
  controller is unreachable, don't raise their own. Fine marks inside a
  symbol keep a fixed weight (only outlines carry status weight), and
  plain lines dash long in caution so it never reads as no-data dots.
- **Alert log** (`alert_log` element): one row per change, newest first;
  advisories read START/END; repeat raise/clear cycles within 5 minutes
  fold into one FLAPPING row per alert; batches separated by rules; paged
  with PG UP/PG DN, always reopening on the newest entries. The log page is
  listed last in `pages`, so it sits just before the alerts (home) page.

## Milestone queue

1. **Real-house check (needs the owner):** run `mfdhome dump-states --scrub`
   against the real Home Assistant, add the result as a fixture, map its
   entities onto `docs/entities.md`, and build the real Electrical, Water,
   HVAC and Security pages against it (in the private config repo).
2. **Home Assistant add-on (app):** built and released (image, Supervisor
   mode, add-on wrapper, `mfdhome addon`, docs) and running on the owner's
   Pi. Latest release `v0.17.2` (see `addon/CHANGELOG.md`).
3. **Roadmap to 1.0** (`docs/roadmap.md`): 0.6 alert lifecycle (severity
   levels and escalation, `clear:`, `links:`/`requires:`), 0.7 page authoring
   (labels clear of diagonals, more built-in symbols), 0.8 live config reload, 0.9
   friend-ready docs (new-house guide, starter config, standalone image,
   time of day, docs/releasing.md; tests/test_docs.py fails when a schema
   key, symbol or channel is missing from page-schema.md), 0.10 house
   pages, 0.11 resilient startup, 0.12 house data (`bridge_zero`,
   statistics values, `older_than`, fraction thresholds, offline render at
   the dump's time), 0.13 house feedback (junction dots off, flow
   arrows off or placed per line, advisories escalate, severity dots
   and a CLR column on 108 x 48 tiles, a sorted band), 0.14 simulation
   and demo (`alerts`, placeholders, per-instance severity, `simulate`,
   `/demo` and `--demo`, `--freeze`, `relay`, `record`); 0.15
   customization (glyphs, `mirror` everywhere, port offsets); next 0.16
   a simpler config (hand-writable), 0.17 `style:`, 0.18 docs and
   examples pass, then 1.0: friends can install and test it, and the
   config format freezes (1.x adds keys; a break only when holding it
   would stall releases). Time of day stays in Home Assistant (Schedule
   helpers).

## Future work (not yet scheduled)

- Preemption (switching displays to an alert's page) may return later; alerts
  would then need a `page` field again (removed while unused).
- Adaptive group layouts (e.g. "flow" to wrap at a width, "fit" to fill a
  box), so large alert sets and arrays don't need manual layout. In addition
  to, not replacing, manual positioning and the fixed grid.
- Flow animation, if wanted: animate the arrows only, never "marching dashes"
  (dashes mean caution).
- Hardware buttons for the mirror (e-ink buttons use the key route).
- An alert timeline page (rows per system across a time window) as a
  graphical companion to the log, if the log proves hard to scan.
- A Pi Zero client for the PNG and key routes.
- Tuning against the E1003's pixels (on hand, not yet mounted):
  `hatch_spacing`, dot spacing and `core_inset` at 1872×1404 in 16 grays.

## Open decisions (ask before settling)

- None at the moment: the e-ink panel is settled (Seeed reTerminal E1003:
  10.3", 1872×1404, 16 grays, `gray16` + `eink_gray`, touch on the soft-key
  strip and on alert tiles and the banner, plus its three top buttons).
