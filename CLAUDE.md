# CLAUDE.md

Guidance for Claude Code when working in this repository.

`mfdhome` draws status pages for a Home Assistant (HA) house in the style of a multifunction display (MFD).
A page is a schematic defined once in YAML, and rendered to each display with that display's theme.
The README introduces the project, and `docs/config/` is the reference for the config format.
This file holds the rules, the structure of the code, and the design decisions with their reasons.

Latest release: `v1.4.0`. The config format is frozen since 1.0; see `docs/roadmap.md`.

## Working style

- For anything larger than a small fix, propose a plan first and wait for approval.
- Keep changes focused, with one concern per commit and clear commit messages.
- When a design decision isn't settled below, ask instead of choosing silently.
- Never put house specifics in this repository, such as real entity ids, names or layouts. The real house config lives in its own private repository, and only generic examples live here.

## Commands

Always run tools through Poetry.

```bash
poetry install                             # dependencies, including the dev group
poetry run pytest                          # tests
poetry run pytest --snapshot-update        # only when a change in output is intended
poetry run ruff check .
poetry run ruff format .
poetry run mypy src
poetry run mfdhome check examples/config   # validate a config
```

A task is done when the tests pass and ruff and mypy are clean.

- Target Python 3.14 or later.
- Add dependencies with `poetry add <pkg>`, or `poetry add --group dev <pkg>` for development tools. Don't edit the dependency lists in `pyproject.toml` by hand, and don't use pip.
- Keep runtime dependencies few. Ask before adding one.

## Secrets

- The HA connection uses `HA_URL` and `HA_TOKEN` from the environment or a local `.env` file.
- **Never commit `.env`, tokens, or real network details.** Never print tokens in logs or test output.
- Do not read the contents of `.env`. Refer to the variable names only.

## Architecture

```
src/mfdhome/
  model/       Pages, elements, bindings, alerts, style: plain data, no I/O
  conditions/  Condition logic, shared by element status and alerts
  config/      Loads and validates YAML; pydantic stays inside this package
  symbols/     Symbols as SVG fragments; registry.py declares each type
  layout/      Anchors, line routing and path geometry, grids
  themes/      The Gruvbox palette and the built-in themes
  render/      Page + states + theme -> SVG; raster.py makes panel images
  sources/     State providers: HA websocket, fixtures, scenarios; also
               staleness, averaging and zero bridging
  mfd/         Alert board (latching, holds, acknowledgement), history
               events, page selection and keys; the caller supplies the clock
  server/      The live runtime, the aiohttp server, panel images, the
               config builder, the add-on wrapper and the relay
  simulate.py, record.py, replay.py, cli.py
  fonts/       The bundled font, the only one used for panel images
tests/
  fixtures/    HA states as JSON, and a test config
  snapshots/   Expected SVG and PNG output
examples/      starter (what a new house copies), config (a full house),
               scenarios, demo, esphome (the panel's firmware), ha
addon/         The HA add-on; repository.yaml makes this repository its
               add-on repository. The root Dockerfile builds the
               standalone image.
```

### Core rules

1. **Rendering is pure.** Render functions take a page, a snapshot of states, a theme and a target, and return SVG. They make no network calls, read no clock and use no randomness, so that output is deterministic and can be snapshot-tested.
2. **HA access lives only in `sources/`.** Everything else works on snapshots. Never import the HA client in `render/`, `symbols/` or `model/`.
3. **Bindings are declarative.** An element binds channels to entities, and the symbol maps them to what is drawn. Add a new kind of binding before writing special logic for a page.
4. **Themes, not conditionals.** Differences between displays belong in the theme, not in `if target == "eink"` branches in render code.
5. **Missing data must render gracefully,** gray and dotted, and never crash. Entities come and go, so configs that name missing ones are normal.
6. **One visual language on every display:**
   - Aqua `#8ec07c` is normal, yellow `#fabd2f` is caution, red `#fb4934` is warning, blue `#83a598` is flow or advisory, and gray `#928374` with dots is unavailable.
   - Symbol shapes are the same in every theme. Palette, stroke weights, tile fill and the attention cue vary.
   - Never rely on color alone. On monochrome themes, symbols show severity by weight and fill. Lines show it by pattern on every theme.
   - Color and pattern are therefore reserved for status. Nothing else may use them, and a config can't set them on an element.

## Code conventions

- Use full type hints. Prefer dataclasses, frozen where practical, and use pydantic only to validate config.
- Generate SVG in Python, without a browser.
- Define pages on a logical canvas, and never use device pixels in a page.
- Write docstrings on public functions, and keep functions small.
- Log with the `logging` module, and never print in library code.

## Testing

- Use the state fixtures in `tests/fixtures/`, never a live HA.
- Snapshot-test the SVG for each page and theme. When a snapshot changes, explain why in the summary of your work.
- Test the edge cases: unavailable entities, missing attributes, extreme values such as negative grid power, and the order of alerts.
- Test that e-paper images only use the panel's colors.
- `tests/test_docs.py` fails when a config key, symbol or channel is missing from the reference. `tests/test_examples.py` checks the example configs.

## Decisions

These are settled.
Each entry says what was decided, why where the reason isn't obvious, and where the code keeps it.
The behavior itself is described in `docs/`.

### Config format

- **YAML 1.2, checked at load.** Bare `on` and `off` stay strings. An unknown key is an error that suggests the closest one, and a removed form is an error that names its replacement.
- **A person can write it by hand.** There is one way to say each thing, defaults cover the common case, and the same idea has the same word everywhere. New keys follow these rules.
- **Every element has an `id`.** Live displays patch the page by id, and errors point to it.
- **Repetition is explicit.** Groups list their items and alerts list their instances, with no templates.
- **Alerts name their system** and aren't nested under it. Nesting would save a line each but indent the largest file by a level.
- **Named conditions can use channels, held ones can't.** A held condition is evaluated once for the whole house on live readings, by `conditions/hold.py` on the runtime's clock. Its value enters the snapshot as `mfdhome.held:<name>`, so render stays pure.
- **A binding from a condition reads entities only,** which rules out cycles between channels.
- **Placeholders are one list** in `defs.yaml`, not a flag on each use.

### Drawing

- **Colors come from Gruvbox.** Aqua replaces its green, because green and yellow are nearly the same under color-vision deficiency. Orange is unused for the same reason.
- **The mirror's background is pure black,** since anything lighter lights up the glass.
- **Manual placement must always remain possible,** for tiles as well as symbols.
- **Lines have no weights or dash styles.** `draw` only sets the shape, and widths come from the theme. A service tag such as `CW` names what a line carries, because color can't.
- **The flow arrow is beside the line,** never over its core, so that the status pattern always shows in full.
- **Flow animation,** if it is ever added, may only move the arrows. Moving dashes would read as caution.
- **Fine marks inside a symbol keep a fixed weight.** Only outlines take the weight of the status, so that the marks stay legible on e-paper.
- **Plain lines use long dashes in caution,** so that they never look like the dots of missing data.
- **Group frames cover lines, and enclosure frames don't.** A duct passes behind a floor, but a pipe enters a cabinet.
- **Mirrored symbols keep their text upright.** `registry.mirrorable` flips ports, box and glyph, except where the glyph is symmetric or carries text.
- **A glyph can't set colors or dashes,** because status decides them. Look a type up with `symbol_spec(type, params)`, which also finds glyphs, so that the registry stays global.
- **The house's style is passed to render** as a `model.style.Style`. Drawing and touch zones both use it, so they always agree. Get a display's theme with `Config.theme(display_id)`, which applies the house's colors.
- **Label scales and the hatch angle are constants** until a house asks to change them.

### Alerts

- **Cautions and warnings latch, advisories don't.** One acknowledgement counts for the whole house, on one shared board that records who and when.
- **Alerts never switch a display's page.** The banner names the most urgent one instead, in this order: warnings before cautions, life safety first within a severity, active before cleared, and newest first.
- **Severity lives on the board.** An alert is raised at a level, and `mfd.alerts.shown` gives the severity to display. Every reader must use it. The board and history store a severity only where it differs from the definition's.
- **An advisory can rise to a caution,** so that one alert can follow one thing from information to attention.
- **Instances become plain alerts at load,** so the runtime knows nothing about `each`.
- **One fault raises one alert.** `links` freeze the alerts behind a failed controller.
- **Every alert has a tile, even when dark,** because dark tiles show what is monitored. When space runs out, dark tiles go first, and lit ones are counted and never dropped.
- **The alert panel keeps a fixed order, and the band sorts.** The band has less room, so its lit tiles come first.
- **System plates carry no status.**
- **All alerts freeze while HA is disconnected.**
- **mfdhome sends no notifications.** It fires events that HA automations route. Only the add-on and the standalone image do so by default, because a second server would notify twice.
- **There is no clock in conditions.** Time of day comes from a Schedule helper in HA.
- **Controlling the house never depends on mfdhome.** It doesn't switch breakers, or arm, disarm or silence an alarm, and no control passes through its server. A device may show a page beside its own controls, which talk to Home Assistant directly and keep working when mfdhome is down.

### Strip charts

- **A chart shows what the alert read,** so `replay.py` runs the alert through the server's `Runtime` over the history. Stale readings are then gaps and bridged zeros are filled, and the hold times come from the same code as live ones.
- **Traces are in the text color,** because the status colors belong to the limits and the alert's bar. A reading past one limit isn't an alert when the condition has other parts.
- **Limits are dashed on every theme,** since a trace and a limit are otherwise alike on monochrome e-paper.
- **Traces are steps,** because Home Assistant only records changes and a reading holds until the next one.
- **A tap acknowledges before it opens a chart,** and the server decides which, so that devices only report touches. `data-chart` and `TouchZone.chart` mark the tiles that may open one.
- **PG UP and PG DN go through a tile's alerts, one chart each,** instead of stacking them, so that each is positioned for its own alert. The order is fixed when the chart opens, so that it doesn't change under the viewer.
- **History is loaded beside the display, never in its way.** `server/charts.py` fetches with a timeout and replays in a worker thread, while the chart reads LOADING. A failure there can't close the connection to HA. An image request waits for the data, because e-paper redraws slowly.
- **A chart's drawing is kept until something on it changes,** because a busy house renders every second.
- **Events come from the alert history, and hold times from the replay,** which the history doesn't record.
- **A held condition is charted as the entities it waits on,** since Home Assistant has no history of its value.

### Displays

- **Pages are never cycled.** A display stays on its page until a viewer changes it.
- **Keys are positions 1 to 4.** Soft keys, the WebSocket and the e-paper route all send a position, and `mfd/keys.py` decides what it does on each page. PREV and NEXT are always at the ends, so every page can be left.
- **LOCK has no timeout and isn't saved.** A locked display can't change pages, so it always shows the LOCK key.
- **Attention cues depend on the display.** LCDs flash at 1 Hz or less, the mirror pulses slowly, and anything shown as an image draws a ring, which `Config.theme` sets for every display with a `panel`.
- **Browsers only receive SVG.** A WebSocket carries updates and key presses, and the client replaces the top-level `<g id>` groups that changed.
- **Touch targets on a tablet are at least 48 px,** for use with gloves.

### E-paper

- **Images use the panel's exact colors, without dithering.** resvg draws with the bundled font, and Pillow maps each pixel to the nearest color. Panels without grays render without antialiasing.
- **The server paces redraws.** The device polls often, and `Runtime.signature` and `page_states` decide whether anything besides measurements has changed. Alerts and open doors then arrive within a poll, while the panel redraws rarely.
- **States redraw, drawings don't.** A battery's fill alone would redraw the panel about 2000 times a day, so `page_states` leaves out what follows a number. Symbols have no limit, so that a door is shown whenever a poll finds it open. Lines wait until the image is a minute old (`LINE_GAP`), because a rate can hover at its threshold.
- **Pages that the keys lead to are rendered ahead,** so that a key press is answered at once. The current page is also rendered with its lock toggled, from the same readings, so that LOCK changes only its own key.
- **Touches are matched against the image last served,** using the zones from `render.zones.touch_map`. These include the soft keys, so that a device doesn't need to know where they are.
- **Averages come from a short buffer in memory,** not from extra HA sensors. Status uses the averaged value, so that a color matches its number, while alerts always use live readings.
- **The example firmware avoids `online_image`,** which takes about 4.5 s for a page, where a whole key press now takes about 0.5 s. `tests/test_esphome_decoder.py` builds its decoder on the host.

### Color LCDs without a browser

- **They use the e-paper routes with `panel: rgb`,** a profile with no palette, so images are antialiased and not quantized.
- **Pages aren't rendered ahead.** Doing so hides how slowly e-paper redraws, which an LCD doesn't need, and it would repeat for every image at a 1 s refresh. `PanelProfile.live` decides this, together with showing live readings by default.
- **The banner is always drawn.** Leaving it out would need a rule for whether a display may hide a warning.

### Server and add-on

- **aiohttp is both the HA client and the server,** which keeps this to one dependency.
- **A bad config never stops the server.** The previous config stays in service, and at startup `stand_in_config` shows the errors on every display. `check` and `render` still fail.
- **State carries over a reload** for everything that is still defined: the board, history, holds, averages, pages and locks.
- **Stale limits measure "unchanged for",** because HA only sends changes. Steady values therefore share a stale group with one that changes.
- **The add-on is built on the device** from the tag `v<version>`, so the version in `addon/config.yaml` and the tag must match. `docs/releasing.md` has the steps.
- **The add-on's command runs under `with-contenv`,** because the base image otherwise hides the container's environment. Explicit `HA_URL` and `HA_TOKEN` take precedence over the Supervisor's.
- **A scenario owns its clock,** which never runs backwards, even on RESET. `simulate` drives the same `Runtime` as the server.

### Config builder

- **It is a prototyping helper, so keep it small.** It has no forms, because they would repeat the schema.
- **The YAML text is the only copy of a page.** The browser holds it, and the server checks and draws whatever it is sent.
- **Drags and added elements go through the YAML parser,** which keeps comments but joins an element in `{...}` over several lines into one. Deleting works on the text instead, because the parser ties the comments below an element to it.
- **It doesn't route lines around symbols,** since pages also run them under frames on purpose.
- **It listens on localhost only,** because it writes files. It also accepts only JSON, which another site's page can't send to it.

### Conventions for examples

- **Battery power** is negative when discharging, and **grid power** is negative when exporting.
- **Whole-home backup** puts the transfer switch between the main breaker and the backup bus. Running islanded is a caution on the switch, and the loss of the grid is a warning.
- **Network links** show the state of the device at the far end. Download is `rate`, and upload is `rate_back`.
