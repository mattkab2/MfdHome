# Changelog

## 1.4.0

- **Strip charts for alerts with instances:** the tile that the instances
  share opens the chart of one, and PG DN goes on to the others, around from
  the last to the first. Lit ones come first, then those raised last. The top
  right shows which one this is, such as `ALERT 2/5`. The tile of a lit
  instance opens its own chart first. A log row still opens only its alert.
- **The log shows where a chart's time goes:** how long it took to fetch, read
  and draw, and to make a panel's image of it.
- **Configs need no changes.**

## 1.3.0

- **Strip charts for alerts:** a tap on an alert's tile with nothing left to
  acknowledge, or on a row of the alert log, opens a chart of the readings
  behind the alert, with its limits and the times it was raised, acknowledged
  and cleared. The first tap on a tile still acknowledges. The keys are BACK,
  PG UP, PG DN and SPAN (1, 6 or 24 hours), and a chart stays open until BACK.
  See `docs/config/displays.md`.
- **The readings come from Home Assistant's recorder,** so an entity that it
  excludes has no data. A busy alert can take a while to load over 24 hours,
  and the log shows how long each chart took to work out.
- **Panels need no new firmware** if they send touches to the touch route. An
  image can take up to 10 s while a chart loads, so give the request a longer
  timeout, such as 15 s.
- **Charts as image files:** `mfdhome dump-history` and `mfdhome render
  --chart` draw one on your computer. See `docs/running.md`.
- **Configs need no changes.**

## 1.2.0

- **A config builder:** `mfdhome edit CONFIG` opens a page's YAML in a browser,
  beside a drawing of it that follows as you type and lists errors by line.
  Drag elements and pull lines into shape in the drawing, add elements and
  connect them, and complete entities and keys with Tab. It runs on your
  computer from an installed mfdhome, not in the add-on, and only edits
  pages. See `docs/running.md`.
- **Nothing changes on the displays,** and configs need no changes.

## 1.1.0

- **Color LCDs without a browser:** `panel: rgb` in `displays.yaml` serves
  full-color images to a device such as an ESP32 with a touch LCD, for use
  with the `lcd` theme. Readings are live, and `refresh` goes down to `1s`
  (default `5s`). An unacknowledged alert has a ring, because an image
  can't flash. See `docs/lcd.md`.
- **Panel images are encoded only in the format the device asks for,** PNG
  or QOI. ETags are computed differently, so each panel fetches its image
  once more after the update.
- **A panel redraws when a state changes:** an open door, a running furnace
  or a new status on the page shows at the device's next poll, not at the
  next `refresh`. Readings still wait for `refresh`, and a line's state
  waits until the image is a minute old. The device needs no change.
- **The touch route presses soft keys:** a device with a touch screen can send
  every touch to `/display/<id>/touch/<x>/<y>`, without knowing where the
  keys are. Firmware that handles touches on the keys itself, as the E1003
  example does, works as before.

## 1.0.1

- **PG UP and PG DN on the alert log were swapped:** PG DN now shows older
  entries, further down the list, and PG UP goes back to newer ones.

## 1.0.0

The config format is now stable: 1.x releases add keys and keep old configs
loading. A config that loads in 0.17 needs no changes.

- **The standalone image builds again:** `.dockerignore` left out the
  example house that the Dockerfile copies.
- **Connection errors in one line:** `dump-states`, `check --ha` and `serve
  --freeze` say why Home Assistant can't be read (a refused token, no
  connection) instead of printing a traceback.
- **Docs rewritten:** the config reference is now `docs/config/`, with a
  page for each config file, and `docs/scenarios.md` and `docs/e-paper.md`
  are split from `docs/running.md`.

## 0.17.3

- **Locking an e-paper panel redraws only its LOCK key:** the server renders
  the page ahead with the lock toggled, from the readings and stamp it shows,
  and the ESPHome example (`mfd_framebuffer.h`) refreshes only the area an
  image changes, not the whole panel. Copy the new header to the panel's
  ESPHome config and reinstall it; an old one keeps working as before.

## 0.17.2

- **Keys stay on screen in a phone's browser:** a display's page fits the
  area the browser shows (`100dvh`). Before, the bottom strip could sit
  behind the address bar.
- **`attention: flash | pulse`** on a browser display in `displays.yaml`
  sets how it marks something unacknowledged, instead of the theme's cue
  (`lcd` flashes, `mirror` pulses).

## 0.17.1

- **A changed `config_repo` is followed:** the checkout's `origin` now
  moves to the new URL. Before, an existing checkout kept fetching from
  the old one: the pulls failed (or kept the old host) and the last copy
  was served.

## 0.17.0

- **Style from the config** (`style:` in `defs.yaml`): alert tiles in the
  panel and the band and system tiles each take a `width`, severity
  `dots` and where CLR goes (`clear: column | corner`); `chars` (the
  longest label line) and `gap` between tiles; the soft keys' `width`
  (system plates follow it) and the bottom strip's `height`; and each
  built-in theme's role colors and background. Checked at load: tiles
  hold their labels, rings stay apart, plates fit, roles stay distinct,
  panels show their theme's colors. `check` warns about an element in
  the bottom strip and a banner squeezed by wide keys.
- **Config break:** `style: {severity_dots: false}` is `tiles: {panel:
  {dots: false}, band: {dots: false}}` (a load error names it). The old
  key never reached the server's tiles.

## 0.16.2

- **A binding from a condition:** a channel binds to `{when: [...]}` or
  `{any: [...]}` and reads `on` while it holds, `off` otherwise (no data
  when everything it reads is missing). Entities only.
- **A furnace's or air handler's blower:** an optional `blower` channel
  runs the fan in place of `action` (`blower_on` states, default `[on,
  true, running]`), so a fan that lags the burner follows a held
  condition, or later a sensor, like the ducts do.

## 0.16.1

- **Held conditions:** `for:` on a named condition in `defs.yaml` shows a
  change only once it has lasted that long: one duration both ways, or
  `{on: 45s, off: 90s}` (a furnace blower's delays). Judged house-wide on
  live readings, so `entity` only; the server updates when one is due, so
  it changes on time. `render` and restarts show the raw value; `simulate`
  plays the delays.

## 0.16.0

- **Load errors name the fix:** an unknown key, type, value or name
  suggests the closest one (`unknown key 'flwo' (did you mean 'flow'?)`),
  and wrong types read in plain words (`expected a duration such as 30s,
  15m, 1h or 7d`, `expected [width, height]`, `required, but missing`)
  instead of pydantic's.
- **Config break: named conditions are bare names.** `when: [grid_lost]`,
  not `[{use: grid_lost}]`, wherever conditions go. `use:` is a load error
  naming the new form.
- **Config break: status levels replace `rules`.** `status: {caution:
  [...]}` and `warning: [...]` (a list that must all hold, or `{any: [...]}`)
  replace `rules: [{level: caution, when: [...]}]`; a `normal` rule never
  changed anything. `rules:` is a load error naming the new form.
- **Config break: pages.** The page id is the file name (`page:` is a load
  error); the page draws its `title` top left, so the `title` text element
  goes (an element with id `title` is a load error) and the status and log
  titles move 10 units down; `canvas` defaults to 1000 × 600. A group's
  `layout: {grid: {...}}` is `grid: {columns, gap}` with `padding` beside it.
- **Config break: removed.** `tile_grid` (a frameless group of tiles says the
  same), a line's `route` and `elbow` (give `via`), a readout's `unit` and a
  gauge's or radon's `unit` param (a binding's `unit` does it), and the long
  anchor and port names (`top-center` is `top`, `center-left` is `left`,
  `middle` is `center`). Each is a load error naming what replaces it.
- **Config break: alerts and defs.** `systems:` is a list of ids, and each
  plate reads its id (`systems: {SEC: {label: SEC}}` is `systems: [SEC]`);
  ids, except a display's, may contain `&` (`F&G`). `averaging: {entities:
  {...}}` in defs is `average: {...}`. Both old forms are load errors naming
  the new one.
- **Displays:** `home` defaults to the first of `pages`.
- **Readout defaults:** `readouts: [rate]` is `{value: rate}`; `format`
  defaults to `auto` (`power` for W or kW, `data_rate` for a data rate,
  `percent` for %, otherwise `number`; gauges too), and line readouts show
  the magnitude (`abs: false` keeps the sign). `readouts: [{value: rate,
  format: power, abs: true}]` is now `readouts: [rate]`.

## 0.15.0

- **`mirror: true` on every symbol whose sides differ:** two-terminal
  symbols (breakers, the transfer switch, combiner, meters, valves and
  fittings, damper, pump, generator) run right to left, or bottom to top
  when vertical, their glyphs turned to match (arrows, a moving valve's
  inlet, a combiner's fuses); the water heater, tank and router swap
  sides. Text stays upright.
- **Port offsets:** `ports: {bottom: {offset: 40}}` on a symbol or group
  slides where its lines attach along the edge (+ right or down), checked
  to stay on the element.
- **User-defined glyphs:** `glyphs:` in `defs.yaml` draws equipment the
  built-in symbols don't cover (rect, circle, line, path, text in the
  glyph's own box, ports on its edges), used by name as a `type`; colors,
  weights and the no-data look come from status as for any symbol.
- **Config break:** an outlet's `facing: left` is now `mirror: true`
  (`facing` is a load error naming it).

## 0.14.4

- **Severity dots show only the severities a tile can reach:** one dot per
  severity in its slot (advisory bottom, caution middle, warning top), not
  every slot up to the highest. A warning-only alert (a leak) has one dot,
  at the top; a caution that escalates has two, middle and top.

## 0.14.3

- **`mfdhome record CONFIG SCENARIO`:** plays a scenario (as `simulate`)
  to each display's PNG frames and an animated GIF, a frame per change,
  panels in their palette, browser displays in full color.
- **`--action NAME`** on `simulate` and `record` plays one of a scenario's
  buttons (a demo story) once.
- **A long banner message no longer runs into the `+N` count:** it is cut
  with "…" to end one pad before it (`BATTERY CRITICAL: HOUSE SHUTDOWN…
  +1` on the E1003).

## 0.14.2

- **A scenario's clock starts as of its states:** `serve --scenario` starts
  at the starting states' newest report (as `simulate` and `render` do),
  so a dump's timestamps (a sensor's `last_seen`) aren't judged against
  today. With `--freeze` that is now.

## 0.14.1

- **Demo:** `mfdhome serve --demo` serves the example house with a demo
  page (`/demo`): buttons for three narrated stories and quick events
  beside every display, RESET for the quiet house. Any scenario's
  `actions:` (steps timed from the press) become buttons.
- **Scenarios in `serve`:** `--speed N`; steps acknowledge (`ack:`), show
  captions across the top of every display (`caption:`) and move the clock
  on (`advance: 1h`, so holds and escalation show at once). Starting
  states' report times are dropped, so a house dump doesn't go stale.
  Offline, the board and history stay in memory unless `--board`/`--history`
  is given.
- **`serve --freeze`:** start a scenario from Home Assistant's states now.
- **`mfdhome relay HOST`:** forward port 8099 to another mfdhome server
  (the house's add-on over a VPN), for a panel on another network.
- **Alert events only with `--events`:** the add-on and the image set it;
  a second `serve` against the same Home Assistant no longer notifies twice.

- **`mfdhome simulate CONFIG SCENARIO`:** runs a scenario once through the
  alerts on a simulated clock (the server's runtime and 30 s tick) and
  prints each raise, escalation, clear, acknowledgement, connection change
  and banner change. Scenario steps take `ack:` (`banner`, `all` or alert
  ids, with `by:`) and `caption:`; `expect:` entries (`lit`, `includes`,
  `banner`) make a scenario a test, exiting 1 on a miss. The example
  scenarios carry expectations.

## 0.14.0

- **Per-instance `severity` and `for:`** in an alert's `each:`: an
  instance's replace the alert's (not with `levels`), so merged alerts don't
  force one severity or hold on every device.
- **Placeholders:** `placeholders:` in `defs.yaml` lists entities used
  before Home Assistant has them. `check --states`/`--ha` doesn't fail on
  them; `check --placeholders` lists them with their uses; `check` warns
  about one used nowhere or one that now exists.
- **`mfdhome alerts CONFIG`:** the alert catalogue as a Markdown table
  (system, alert, severity, tile, hold, condition), one row per alert; a
  parameterized one names its instances.

## 0.13.2

- **Alert events in Home Assistant:** every raise, escalation, clear and
  acknowledgement is fired as an `mfdhome_alert` event (alert, system,
  severity shown, message, label, who acknowledged), so Home Assistant
  automations can send notifications. Events made while Home Assistant is
  unreachable are sent on reconnect. `examples/ha/notify.yaml` routes them
  to a phone by severity.

## 0.13.1

- **Severity dots keep their places:** advisory at the bottom, caution in
  the middle, warning at the top. A lone advisory dot was centered and read
  as a caution's.

## 0.13.0

**Config break:** tile labels hold 7 characters a line (from 8). A label
without a space to wrap at (`HUMIDITY`) is a load error; give a shorter
`short`. Labels with a space wrap onto two lines (`GRID DIS`), so most
configs load unchanged.

- **Junction dots off:** `style: {junctions: none}` in `defs.yaml`. Pipes
  now join cleanly with or without the dot: every wall, then every hollow,
  then cores, so an idle pipe no longer cuts into a flowing core at a joint.
- **Flow arrows off or placed:** `flow: {arrow: false}` drops a line's
  harpoon (the core still shows flow); `flow: {arrow: {along: 0.8}}` places
  it. `mfdhome check` warns about a harpoon hidden under a group's frame.
- **Advisories escalate:** `levels` may start with an advisory, and
  `escalate` works on an advisory (to a caution) as on a caution. While it
  shows an advisory an alert behaves as one; once it rises it latches and
  needs acknowledging.
- **Alert tiles:** 108 x 48, severity dots down the left (how bad the alert
  can get, filled to how bad it is), CLR rotated down the right, labels
  centered. `style: {severity_dots: false}` turns the dots off.
- **Sorted band:** the band on taller displays puts each system's lit tiles
  first, worst first, 8 slots a row; a long system no longer pushes a later
  one out of the band.

## 0.12.0

- **Statistics values:** a binding or condition can read Home Assistant's
  statistics instead of a state: `{entity: sensor.gas, stat: change, window:
  today}` (`stat`: `change`, `mean`, `min`, `max`; `window`: `today`,
  `week`, `month` or a duration). Fetched at start, every 5 minutes and
  after a config reload; `check` names entities without statistics;
  `dump-states --config DIR` stores them for offline use.
- **Age condition:** `older_than: 25h` is true when a timestamp value is
  older than that (a sleeping sensor's last contact, a last backup). Alerts
  judge it at the runtime's clock, status at the render time.
- **Thresholds as a fraction of another value:** a compared value takes
  `scale` (multiplied before `offset`): `gt: {entity: sensor.link_speed,
  scale: 0.8}`.
- **Zero bridging:** `bridge_zero: {sensor.x: 60s}` in `defs.yaml` makes a 0
  within 60 s after a non-zero reading count as that reading, for counters
  polled faster than they refresh. Pages, averages and alerts see it.
- **Offline render at the dump's time:** `render --states` judges staleness,
  averaging and ages as of the dump's newest report; `--now` sets another
  time.
- Durations take days (`7d`).

## 0.11.0

- **Resilient startup:** a config that doesn't load at startup no longer
  stops the server (under the add-on, a crash loop the watchdog gave up
  on). It's logged and every display shows a CONFIG ERROR page listing the
  problems until a config loads, by an edit or a pull; alerts are frozen
  meanwhile. A failed first clone is retried by the pulls. The server exits
  only for a port in use or bad arguments; `check` and `render` still fail.
- **Narrower tiles (breaking):** tiles are 96 x 48 and labels at most 8
  characters (was 120 and 11), checked at load, `tile` labels too. The band
  fits nine slots a row (14 apart; was seven); the alerts page keeps its six
  columns of 140-wide frames, tiles centered. A parameterized alert's tiles
  go on two lines (its `short` over the instance's) for every instance when
  any instance's label is over 8 characters. Shorten labels before updating:
  `mfdhome check` names each one.
- **Touch acknowledgement on e-paper panels:** `POST
  /display/<id>/touch/<x>/<y>` (panel pixels) acknowledges the alert tile
  (alerts page, band, system tiles) or banner under the touch on the image
  last served, like a tap in a browser. The ESPHome example sends touches
  above the keys and on the banner; update your panel's config to match.

## 0.10.1

- **Group frames mask the lines beneath them:** a group's frame is filled
  with the background, so a line passing under it (a return duct behind a
  floor) is hidden inside it, in every status. Enclosure frames stay
  unfilled.
- **`radon` readout:** the radiation trefoil in a square, the reading in a
  box on its right (`value`, `format` default `{:.1f} pCi/L`). Convert Home
  Assistant's Bq/m³ on the binding: `scale: 0.027027`.

## 0.10.0

- **Mirrored HVAC symbols:** `furnace`, `air_handler`, `condenser` and
  `humidifier` take `mirror: true`, swapping their sides (return air on the
  right, refrigerant and gas on the left), so a system on the left of a
  page keeps its condenser and gas outside it.
- **Humidifier:** air ports `in` (left) and `out` (right) replace `duct`
  (use `in` where `duct` was), so it sits inline in a duct, upstream of a
  filter say; a `panel` channel takes its water panel's remaining life (%)
  for a readout, like a filter's.
- **Frames over lines:** group frames now draw above every line, so a line
  crossing a frame passes under it (a duct between a floor's gauges).
  Enclosure frames stay beneath the pipes entering the cabinet.
  `over_lines` switches either. Pages look the same unless a line crosses
  a group's frame.

## 0.9.0

- **Docs for a new house:** `docs/new-house.md` walks from install (a
  release tag via pipx) through the starter config, your entities, offline
  checks and deployment. `examples/starter/` is a minimal config to copy,
  with states to run it without Home Assistant.
- The standalone image (mounts, variables, pulling a repository via
  `options.json`) is documented in `running.md`; time of day through
  Schedule helpers in `page-schema.md`; releasing in `docs/releasing.md`.
- Docs corrected against the code (anchor names, element types, stale
  limits on steady values). The example house groups its battery's stale
  limits instead of a house-wide default.

## 0.8.0

- **Live config reload:** the server reloads the config once its files
  change, without a restart: alerts, acknowledgements, history, holds,
  averages and each display's page and lock carry over; browsers reload
  the page and e-paper panels redraw at their next poll. A config that
  doesn't load is logged and the previous one keeps serving.
- **Add-on:** pulls the config repository every `config_poll` (new option,
  default `5m`; `0`: only at start). A failed pull keeps the current copy,
  warns once per outage and retries; git and ssh time out instead of
  hanging.

## 0.7.1

- **Stale groups:** `stale_after` `groups` make one device's entities stale
  together, only once none of them has reported. Home Assistant sends
  websocket clients changes only, so a limit on a value that holds steady
  (a battery's charge, an idle battery's power) marked it unavailable
  while the device was reporting fine. The docs now say what a limit
  measures.

## 0.7.0

- Labels on a slanted line (`route: straight`) take the corner on the open
  side of it instead of centering beside it, where the line ran through
  them. Horizontal and vertical lines are unchanged.
- **New symbols:** `generator`, `ev_charger` (cable while plugged in, plug
  filled while charging), `humidifier` (ports `water` and `duct`) and
  `appliance` (a code such as `WSH`; running on states, or on a power
  `threshold` for a smart plug).

## 0.6.0

- **Alert levels:** `levels` gives one alert a caution and a warning
  condition (battery low, then critical) instead of two alerts. Rising to a
  higher level escalates it: it needs acknowledging again and logs
  ESCALATED; until acknowledged it shows the highest severity reached, then
  follows its level down. `for:` holds escalations too. The board and
  history record an alert's severity where it differs from its definition's;
  0.5 files load unchanged.
- **Escalation with time:** `escalate: 30m` makes a caution a warning once
  it has been active that long.
- **Separate clear condition:** with `clear:`, an active alert stays raised
  until `clear` holds (raise above 80, clear below 75).
- **Links:** `links:` names what alerts depend on (a controller, a mesh)
  by a condition; while it fails, alerts that `requires:` it are frozen: no
  raise, no clear, no log rows, tiles as they were.
- Durations (`for:`, `escalate`, `stale_after`, `refresh`) are never
  negative, and `escalate: 0` is an error (it was silently ignored). How
  the options combine is in "Combining options" in `docs/page-schema.md`.
- The example config uses them: the battery is one alert with two levels
  (`battery`, replacing `battery_low` and `battery_critical`), continuous
  flow escalates after two hours, indoor humidity clears only well back in
  range, and the UniFi device alerts require a `unifi` link.

## 0.5.0

Upgrading: give every alert whose message is over 11 characters a `short`
tile label, and move `annunciator` from `displays.yaml` into the pages
(`annunciator: [GRID, BATT]`); `mfdhome check` names each place. Then
consider an `alert_panel` for the status page.

- An ESPHome example for the Seeed reTerminal E1003 (`examples/esphome/`):
  it decodes each page straight into the panel's framebuffer and reads it
  in one go, so a key press reaches the panel in about half a second (over
  6 s through `online_image`). The example config's `main_floor` display is
  now that panel (`gray16`, 1872×1404). See "ESPHome example" in
  `docs/running.md`.
- A cased line with no data draws its walls as two rows of small square
  dots, one on every corner and end, instead of round dots across the whole
  pipe (which the hollow cut into half-circles, oddly at bends and joints).
- A junction where every line has no data shows a ring in the no-data color
  instead of a solid dot in the normal one.
- Annunciator tiles are 120 × 48 (were 160 × 64), with labels at the text
  size (up to 11 characters); the e-paper attention ring sits 5 units out
  (was 6), so neighbors' rings no longer touch.
- **Alert panel** (`alert_panel`, the example's status page): every alert as
  a tile, in columns of systems, each framed under a system plate (a
  soft-key-sized plate naming the system). Dark tiles show what is
  monitored. Alerts take a `short` tile label (at most 11 characters; a
  longer message without one is a load error). The example moves its leak
  alerts into WATER.
- **The band below a page on a taller display shows the page's own
  systems**, each one's plate and alert tiles, instead of every system's
  tile: list them in the page as `annunciator: [WATER]`. `annunciator` in
  `displays.yaml` is gone (remove it: it is now a load error).
- Once every alert is acknowledged, the banner turns quiet (outlined,
  steady) and names the most urgent caution or warning still active in a
  system the page doesn't show, instead of disappearing.
- **Parameterized alerts:** an alert with `each` is one alert per instance
  (a leak sensor, a thermostat, a switch), each raised, acknowledged and
  logged on its own, sharing one tile: one dark `LEAK` tile, or a tile per
  wet sensor (`LEAK BSM`, `LEAK KTCH`). Instances give an `entity` (filling
  the alert's condition items that name none) or their own condition. The
  example uses them for leaks, pressure, gas detectors, cooling,
  thermostats, filters, switches, access points and uplinks; their alert
  ids changed (`leak.wh` for `leak_detected`, and so on).
- Tapping a tile acknowledges exactly its alerts (a system tile: all of the
  system's), named in the tile's `data-ack`; frames no longer carry a tile
  map.

## 0.4.1

- After each new image, an e-paper display's next pages (the ones PREV,
  NEXT and ALERTS would open) are rendered in the background, so the image
  after a key press is ready at once instead of taking a render (about
  0.8 s on a Raspberry Pi 5). A page rendered ahead is used only while
  nothing but measurements has changed since and the display's `refresh`
  hasn't passed.

## 0.4.0

- A tall display no longer shows its annunciator band on a page whose tiles
  are in a `tile_grid` (the status page): they were shown twice.
- E-paper images are quantized to the panel's colors in Pillow instead of
  pixel by pixel in Python: about 40 times faster, and identical output, so
  a key press reaches the panel sooner.
- E-paper images are also served as QOI (`/display/<id>.qoi`), which an
  ESP32 decodes in half the time of the PNG: a 1872×1404 page in 2.7 s
  instead of 5.8 s on a reTerminal E1003. Point an ESPHome panel's
  `online_image` at `.qoi` with `format: QOI`.

## 0.3.0

- **Config change:** a line's `casing` is replaced by `draw`: `cased`
  (default), `plain` (was `casing: false`) or the new `wavy`, a sine wave
  for radio links. A config that still says `casing` won't load; change
  `casing: false` to `draw: plain`.

## 0.2.0

- Taller displays (a 4:3 e-paper panel showing 5:3 pages) fill the extra
  height with a band of annunciator tiles, so every page shows the house's
  status; `annunciator` in `displays.yaml` picks the systems (default: all).
- The server paces e-paper redraws: let the panel poll often (every 30 s).
  It gets a new image when its `refresh` has passed, or at once when an
  alert, acknowledgement, key press or page change makes one due.
- New `eink_gray` theme for 4- and 16-gray panels: walls, rooms and no-data
  marks in dark gray, unlit tiles in light gray.
- Condensers take a `power` reading.

## 0.1.0

- First add-on release: connects through the Supervisor, pulls the house
  config from git, keeps the alert board and history in the add-on's data
  (included in Home Assistant backups).
