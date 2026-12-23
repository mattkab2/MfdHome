# Running mfdhome

## Setup

From a release (what a house config needs), or from a clone (development):

```bash
pipx install "git+https://github.com/mattkab2/MfdHome@v<version>"
poetry install && poetry run mfdhome ...
```

Home Assistant access comes from `HA_URL` and `HA_TOKEN` (a long-lived access
token), set in the environment or in a local `.env` file:

```
HA_URL=http://homeassistant.local:8123
HA_TOKEN=...
```

`.env` is gitignored, and variables already set in the environment win. As a
Home Assistant add-on, set neither: mfdhome then connects through the
Supervisor with the token it provides (see [addon/DOCS.md](../addon/DOCS.md)). The
token is only ever sent to Home Assistant: it's never logged, never shown, and
never reaches a display's browser.

Keep your house's config (`defs.yaml`, `alerts.yaml`, `displays.yaml`,
`pages/`) in its own private repository. Point the commands at it with a path
argument or `MFD_CONFIG`. Start one from `examples/starter/`:
[new-house.md](new-house.md).

## Commands

| Command | What it does |
|---|---|
| `mfdhome check CONFIG` | Validates the config and reports every problem with file and line. Also warns (without failing) about flow arrows hidden under a group's frame. |
| `mfdhome check CONFIG --ha` | Also lists every bound entity that doesn't exist in Home Assistant, with where it's used. |
| `mfdhome check CONFIG --states FILE` | The same, against a saved states dump instead of a live HA. Entities in `placeholders` (defs.yaml) don't fail either; `check` warns about one that now exists. |
| `mfdhome check CONFIG --placeholders` | Also lists the placeholder entities and where each is used. |
| `mfdhome alerts CONFIG` | Prints the alert catalogue as a Markdown table, by system: severity (`A`, `C`, `W`; `A/C` for levels; `C after 55m` for `escalate`), tile, hold and condition. A parameterized alert is one row naming its instances; `{entity}` stands for each instance's own entity. `-o` names a file. |
| `mfdhome dump-states -o states.json --scrub` | Saves HA's current states as a fixture. `--scrub` keeps only the attributes pages read (units, device and state classes, thermostat and water heater temperatures, setpoints and action, positions), drops names, and drops people and location domains. `--config DIR` also stores the statistics that config reads (`stat`, `window`). |
| `mfdhome render CONFIG DISPLAY` | Renders one display once, to `DISPLAY.png` for e-paper panels or `DISPLAY.svg` otherwise. `--states FILE` renders a saved states dump (alerts included) as of its newest report, so a dump taken a while ago doesn't render as stale; `--now TIME` (ISO 8601) renders as of another time. `--page` picks a page, `-o` names the file. |
| `mfdhome serve CONFIG` | Runs the live display server (see below). |
| `mfdhome serve CONFIG --states FILE` | The same, from a fixed states dump instead of Home Assistant. |
| `mfdhome serve CONFIG --scenario FILE` | The same, replaying a scripted scenario instead of Home Assistant; `--speed 10` plays it ten times faster, `--freeze` starts it from Home Assistant's states now (see "Demos"). |
| `mfdhome serve --demo` | The example house with its demo page, `/demo` (see "Demos"). |
| `mfdhome relay HOST` | Forwards this machine's port 8099 to the mfdhome server at `HOST` (`HOST:PORT` for another port; `--port` to listen elsewhere), e.g. the house's add-on over a VPN (see "Demos"). |
| `mfdhome simulate CONFIG FILE` | Runs a scenario once through the alerts on a simulated clock and prints what raises, escalates, clears, is acknowledged and shows in the banner; exits 1 if an `expect:` fails (see "Testing alerts"). `--until 2h` stops early; `--start TIME` (ISO 8601) sets the clock (default: the states' newest report); `--action NAME` plays one of its buttons once, after its steps. |
| `mfdhome record CONFIG FILE` | Plays a scenario as `simulate` does and writes each display's frames to `record-<scenario>/<display>/0001.png`, ... and an animated `<display>.gif` (see "Recording"). `--display ID` (repeatable) picks displays, `-o` the folder; `--action`, `--until` and `--start` as for `simulate`. |
| `mfdhome addon` | What the container runs: reads the add-on's options (`/data/options.json`), pulls the config repository into `/config`, then serves it with the board and history in `/data` (see [addon/DOCS.md](../addon/DOCS.md)). |

Add `-v` before the command for debug logging.

## Developing without Home Assistant

`--states` and `--scenario` run the whole server (displays, alerts, the
board, history and the log) with no Home Assistant at all, so pages can be
built and checked anywhere. `HA_URL` and `HA_TOKEN` aren't needed.

A scenario is a starting states file plus timed steps, optionally looping:

```yaml
states: house_normal.json        # relative to this file; HA /api/states shape
loop: 4m                         # optional: start over after this long
steps:
  - at: 20s
    set:
      binary_sensor.grid_connected: "off"                         # a state (attributes kept)
      sensor.grid_power: {state: "0", attributes: {unit_of_measurement: W}}  # replaced
  - {at: 2m, connected: false}   # Home Assistant goes away (alerts freeze)
  - {at: 130s, connected: true}
  - {at: 3m, remove: [sensor.grid_power]}                          # an entity disappears
  - {at: 4m, ack: banner, by: tablet}   # acknowledge: banner | all | [alert ids]; by: default scenario
  - {at: 5m, caption: Power is back}    # shown from here on (demo); "" clears it
  - {at: 6m, advance: 2h}               # the clock jumps on: holds and escalation play out
expect:                          # for 'mfdhome simulate'
  - {at: 30s, lit: [grid_lost], banner: grid_lost}
actions:                         # buttons on /demo (not with 'loop'); steps timed from the press
  door_open:
    label: DOOR LEFT OPEN        # default: the name in capitals
    steps:
      - {at: 0s, set: {binary_sensor.front_door: "on"}}
      - {at: 2s, advance: 10m}
```

The scenario's clock starts at the starting states' newest report (a dump's
`last_seen` times read as they did when it was taken); their report times
are then dropped, so nothing in a house dump goes stale as the scenario
runs. Offline (`--states`, `--scenario`), the
board and history stay in memory unless `--board` or `--history` is given.

Steps play in real time, so hold times (`for:`), latching, the banner, ACK
and the log all behave as they would live. `examples/scenarios/` has a quiet
example house and looping scenarios for the example config: a grid outage,
a water heater leak closed off by the smart shutoff, a break-in, a network
outage (the shop switch drops and the mesh repeater goes quiet), and spiky
loads (a kettle, a passing cloud: watch the tablet and the e-ink panel side
by side):

```bash
mfdhome serve examples/config --scenario examples/scenarios/grid_outage.yaml
```

### Testing alerts

`mfdhome simulate CONFIG FILE` plays a scenario through the same runtime
the server runs (holds, latching, escalation, links, acknowledgements),
updated at each step and on the server's 30 s tick, without waiting for
real time. It runs once (no `loop`), until the last step or expectation
and whatever holds and escalations are still running (not those already
running in the starting states: a house dump's 24 h hold), and prints one
line per change:

```
   0:00:20  RAISED    WARNING  grid_lost: GRID POWER LOST
   0:00:20  BANNER    grid_lost
   0:01:30  RAISED    CAUTION  battery: BATTERY LOW
   0:02:00  CONNECTION LOST
```

`expect:` entries make a scenario a test, checked at `at` after that
moment's steps: `lit` lists exactly the alerts lit (active, or cleared and
not yet acknowledged; `[]` for none), `includes` some that must be among
them, `banner` the alert the banner names (`null`: no banner). Alerts
already lit in the starting states count: against a house dump, list them
or use `includes`. Any miss is
printed and `simulate` exits 1. Readings don't age in a simulation: write a
sensor going quiet as `unavailable` or `remove`. `serve` ignores `expect`,
and a simulation leaves out `actions`. The example scenarios carry
expectations and run as tests.

### Recording

`mfdhome record CONFIG FILE` plays a scenario (as `simulate`) and draws a
frame for each display whenever what it shows changes: alerts, captions,
values (an e-paper panel's "as of" stamp alone doesn't count). Each display
gets numbered PNGs and an animated GIF to share without a server. A frame
shows for a second per minute of scenario time it covers, from 2.5 s (time
to read a caption) to 5 s. E-paper displays are drawn in their panel's
palette, browser displays in full color; flashing and pulsing cues show
steady. A demo story:

```bash
mfdhome record examples/config examples/demo/demo.yaml --action grid_story
```

### Demos

`mfdhome serve --demo` serves the example house; open
`http://localhost:8099/demo`. Every display is beside a column of buttons:
three narrated stories (a grid outage down to a critical battery, a leak
closed off by the shutoff, a network fault that lights one alert), and
GRID LOSS, SENSOR BATTERY DIES and DOOR LEFT OPEN. Captions run across the
top of every display; RESET brings back the quiet house with an empty
board. The buttons are the `actions` of `examples/demo/demo.yaml`; any
scenario with `actions` gets the page (`serve CONFIG --scenario FILE`, then
`/demo`).

**The real house, frozen:** `serve CONFIG --scenario FILE --freeze` starts
the scenario from Home Assistant's states now (`HA_URL`/`HA_TOKEN`; over a
VPN, use Home Assistant's address, since `homeassistant.local` doesn't
cross it), with the statistics the config reads. Its `states:` file isn't
read. Alerts lit at home start lit and unacknowledged: begin the scenario
with `{at: 0s, ack: all}` to start quiet.

**Taking the panel along:** the panel fetches from the `server` its firmware
names (`examples/esphome/`) on the Wi-Fi it knows. Away from home:

1. Run a hotspot on the laptop with the home Wi-Fi's name and password, or
   flash the panel with the venue's Wi-Fi.
2. Flash the panel with `server` set to the laptop on that network
   (`esphome -s server http://10.42.0.1:8099 run ...`; 10.42.0.1 is
   NetworkManager's default hotspot address); flash it back afterwards.
3. Serve on the laptop:
   - `mfdhome serve --demo`: the example house.
   - `mfdhome relay <pi-address>`: the house itself, live, over a VPN to
     home (the Pi's LAN address). The panel's keys and touches act on the
     house: an acknowledgement is real.
   - `mfdhome serve CONFIG --scenario FILE --freeze`: the house as it is
     now, with the scenario's buttons.

Allow port 8099 through the laptop's firewall.

## Serving displays

```bash
mfdhome serve CONFIG --port 8099 --board var/board.json
```

- **Display URLs:** each display in `displays.yaml` is served at
  `http://<server>:8099/display/<id>`. Open that URL in the display's kiosk
  browser. `/` lists them all.
- **Access:** run it on your local network only. If `MFD_DISPLAY_TOKEN` is set,
  every URL needs `?token=<that value>`; put it in each kiosk's URL.
- **Alert board:** latched and acknowledged alerts are saved to the `--board`
  file and survive restarts.
- **Alert history:** every raise, clear and acknowledgement is appended to the
  `--history` file (`var/history.jsonl`, one JSON event per line) and kept
  for `--history-days` days (default 14). Only changes are recorded, so an
  alert that stays raised adds nothing until it clears.
- **Alert events in Home Assistant:** with `--events` (the add-on and the
  image set it), every raise, escalation, clear and acknowledgement is also
  fired in Home Assistant as an `mfdhome_alert` event, for automations to
  send notifications (mfdhome itself sends none). Only one server per house
  should: a second one (a laptop serving against the real Home Assistant)
  would notify twice.
  Its data: `kind` (`raised`, `escalated`, `cleared`, `acked`), `alert` (the
  id, `leak.kit` for an instance), `system`, `severity` (the one shown),
  `message` and `short` (at that severity), `life_safety`, `by` (the display
  that acknowledged) and `at` (ISO time). Events made while Home Assistant
  is unreachable (acknowledgements; alerts are frozen) are fired once it's
  back, the newest 100 kept; a restart loses them. Firing events needs an
  admin token: a refusal is logged. `examples/ha/notify.yaml` is a package
  that routes them by severity to a phone.
- **Acknowledging:** tap the banner to acknowledge the alert it names, or tap
  a tile to acknowledge its alert (a system tile: all of that system's).
  Acknowledgements count for the whole house.
- **Soft keys:** displays with more than one page get four keys at the
  bottom: PREV and NEXT at the ends, and two that depend on the page (ALERTS
  and LOCK; ACK and LOCK on the alerts page; PG UP and PG DN on log pages).
  ALERTS jumps to the alerts page and, like ACK, is lit while something
  needs acknowledging. LOCK ignores every tap except LOCK until it's tapped
  again. A display with one page (like the mirror) has no keys.
- **Live behavior:** displays update within a fraction of a second of a
  change in Home Assistant. Data that stops arriving goes dotted after its
  `stale_after` limit (steady values need a stale group: see
  [Stale data](config/defs.md#stale-data)). If Home Assistant is unreachable, everything shows as
  unavailable until it reconnects, and the display shows "OFFLINE" while its
  own connection to the server is down. Alerts are frozen while Home
  Assistant is unreachable, so a network blip doesn't raise or clear
  anything; the history records the connection being lost and restored.
- **Config reload:** the server checks the config's files every 30 s and
  reloads once they've changed and held still for a check. The board,
  history, holds, averaging samples and each display's page and lock carry
  over (for what's still defined); browsers reload the page, and e-paper
  panels get a new image at their next poll. A config that doesn't load is
  logged and the previous one stays in service.
- **A bad config at startup** doesn't stop the server: it's logged, and
  every display in `displays.yaml` shows a CONFIG ERROR page listing the
  problems (file, line, message; also on `/`) until a config loads, by an
  edit or a pull. Alerts are frozen meanwhile; the board waits for the real
  config. Without a `displays.yaml` that loads by itself (or before the
  add-on's first clone succeeds) there are no displays to show it on: see
  the log or `/`. The server exits only when it can't start: a port in use,
  no Home Assistant credentials. `mfdhome check` and `render` still fail on
  a bad config.

## Standalone image

For Home Assistant in plain Docker, or another host. Build it from this
repository (the add-on builds `addon/Dockerfile` instead):

```bash
podman build -t mfdhome .           # or docker
podman run -p 8099:8099 -e TZ=America/New_York \
    -e HA_URL=http://192.168.1.10:8123 -e HA_TOKEN=... \
    -v ./house/config:/config:ro -v mfdhome-data:/data mfdhome
```

| Mount / variable | Use |
|---|---|
| `/config` | The house config (`defs.yaml`, `alerts.yaml`, `displays.yaml`, `pages/`), reloaded when it changes |
| `/data` | `board.json` and `history.jsonl` |
| `TZ` | Time zone of the e-paper stamp and the log (default UTC) |
| `HA_URL`, `HA_TOKEN` | Home Assistant; give an address, since `homeassistant.local` (mDNS) usually doesn't resolve in a container |
| `MFD_DISPLAY_TOKEN` | Optional display token |

The image runs `mfdhome addon`: a `/data/options.json` with the add-on's
options (`config_repo`, `deploy_key`, `config_poll`, ...) makes it clone and
pull the config repository into `/config/house` as the add-on does (mount
`/config` writable then). The image also holds the example house:
`podman run -p 8099:8099 mfdhome mfdhome serve --demo`.

## E-paper displays

A display with a `panel` in `displays.yaml` is served as an image that the
device polls for, as PNG or QOI:

| Route | What it does |
|---|---|
| `GET /display/<id>.png` | The current page, at the display's `size`, in the panel's colors only. |
| `GET /display/<id>.qoi` | The same image as QOI: about three times larger, but far simpler to decode. The ESPHome example below decodes it straight into the panel's framebuffer in about 0.1 s (1872×1404). Prefer it on ESPHome. |
| `POST /display/<id>/key/<1-4>` | Presses key 1 to 4 (left to right), like the soft keys: what it does depends on the page shown, and the lock applies. |
| `POST /display/<id>/touch/<x>/<y>` | A touch at pixel (x, y) of the image last served: on an alert tile it acknowledges that tile's alerts, on the banner the alert it names, like a tap in a browser; anywhere else nothing. The lock applies. |

Both take `?token=...` when `MFD_DISPLAY_TOKEN` is set.

- **Averaged values:** the image is rendered when the device fetches it, and
  its measurements (power, flow, temperature, throughput: whatever Home
  Assistant marks `state_class: measurement`) show their time-weighted
  average over the display's `refresh`, 5 minutes by default. A kettle or a
  passing cloud then nudges the numbers instead of being held on the panel
  until the next refresh. On/off states, text states, totals and attributes
  (setpoints) always show as they are now, a sensor that is unavailable now
  shows no data, and alerts always judge live readings. After a restart the
  window fills over its first period. See "Displays" in
  `docs/config/displays.md` for `refresh`, `average` and per-entity overrides.
- **The server paces redraws:** poll often (every 30 s suits most panels).
  The server keeps sending the same image until the display's `refresh` has
  passed, or something besides the measurements changes (a new, cleared or
  acknowledged alert, a key press, a lost Home Assistant connection), so new
  alerts reach the panel within a poll while it still redraws only every few
  minutes. If the device polls less often than about every 2 × `refresh`,
  the server logs a warning once.
- **Cheap polling:** every image carries an `ETag`. A request with that tag in
  `If-None-Match` gets `304 Not Modified` while the image is unchanged, so the
  device need not redraw.
- **"As of" stamp:** the bottom strip shows when the content last changed, as
  seen at a fetch (server local time), so an unchanged page keeps the same
  image. On an averaging display `AVG 5M` sits above it, so nobody takes the
  numbers for live ones. A device that fails to fetch should mark that itself
  (the ESPHome example below draws OFFLINE), because a frozen image looks
  exactly like a quiet house.
- **Keys:** the key labels are drawn along the bottom strip when the display
  has more than one page; mount the four buttons beneath them. Buttons send
  their position, and the label above each says what it does on that page,
  including ACK on the alerts page, so alerts can be acknowledged without a
  touchscreen. With one, send touches above the keys (and on the banner
  between them) to the touch route: the server keeps the tiles' places on
  each image it serves, in the alerts page and the band alike. Fetch right
  after a touch; a touch that acknowledged something changes the image.
- **Refresh:** a page change from a button press shows on the next fetch, so
  have the device fetch right after a press. Whenever a panel gets a new
  image, the server renders the pages its keys would open (PREV, NEXT,
  ALERTS) in the background, and the current page as LOCK would leave it
  (same readings and stamp), so that fetch finds its image ready; it is
  used while nothing but measurements has changed and the `refresh` hasn't
  passed, stamped with the time it was rendered. Pick a `refresh` that suits the
  panel: a few minutes for mono and gray panels, longer for six-color panels,
  which take 15–30 s to redraw. Averaged numbers usually change a little from
  one refresh to the next, so expect a redraw at most refreshes.

Check a layout without a device:

```bash
mfdhome render CONFIG main_floor --states tests/fixtures/electrical_islanded.json --page electrical
```

### ESPHome example

[`examples/esphome/`](../examples/esphome/) has a complete config for a Seeed
reTerminal E1003 (10.3", 1872×1404, 16 grays, ESP32-S3 with PSRAM, touch and
three buttons): `mfd-panel.yaml`, and `mfd_framebuffer.h` to save next to
it. Its display in `displays.yaml`:

```yaml
main_floor:
  theme: eink_gray
  size: [1872, 1404]
  pages: [status, electrical, water, hvac, security, network, log]
  panel: gray16
```

A key press reaches the panel in about half a second:

| Step | Time |
|---|---|
| Key drawn black (a fast DU update of just that key) | at once |
| A 0.1 s pause (so that update starts), `POST` the key, fetch the page (rendered ahead) | ~0.25 s |
| Read the page (60–140 KB) | 15–55 ms |
| Decode it into the framebuffer | 80–150 ms |
| Panel redraw, of the area that changed | the panel's own (GC16) |

What makes it fast, each measured on the device:

- **No `online_image`.** Through `online_image` and `it.image`, a 1872×1404
  page takes about 4.5 s: a decoded copy in memory, then drawn pixel by
  pixel. `mfd::Framebuffer::draw_qoi` decodes the QOI straight into the
  it8951 driver's 4-bit framebuffer (honoring its mirror and invert
  settings), writing runs of one gray a byte at a time, and marks the area
  that changed for the next update.
- **Only what changed is refreshed.** The driver sends and redraws the
  rectangle around the changed pixels (widened to 32-pixel columns): for LOCK,
  its key. It cleans the whole panel every `full_update_every` updates.
- **The page is read in one go.** `http_request`'s `capture_response` reads
  only what has arrived at each pass of the main loop (every 16 ms), about
  200 KB/s. The fetch script instead calls `mfd::read_body` from
  `on_response`, which reads the whole body at Wi-Fi speed into a reused
  PSRAM buffer.
- **Wi-Fi sized for a page.** `network: enable_high_performance` gives a
  512 KB TCP window but leaves the Wi-Fi driver's receive buffers at their
  defaults, and pages over about 64 KB then read 3–9 times slower (frames
  dropped and resent). The `sdkconfig_options` in the example add the
  buffers ESPHome itself uses for high-performance Wi-Fi, in PSRAM.
  `power_save_mode: none` keeps the radio awake (the panel is on USB power).
- **Polls are cheap.** The device fetches every 30 s with the last ETag in
  `If-None-Match`; an unchanged page is a `304` and nothing is drawn. After
  a key press it fetches without the ETag, so the whole page comes back and
  also clears the black key. After a touch above the keys it posts the
  touch and fetches with the ETag: redrawn only if that acknowledged
  something.

The device draws OFFLINE over the page when a fetch fails, and the battery
voltage and Wi-Fi signal appear in Home Assistant (an alert on the voltage
notices the panel running on its battery). Other ESPHome panels can reuse
`mfd::decode_qoi`, which writes any 4-bit framebuffer laid out the same way;
`tests/test_esphome_decoder.py` builds it with the host's compiler and
checks it against the server's own images.

A Raspberry Pi (or any other device) uses the same routes: fetch the PNG
with `If-None-Match`, draw it when the response is `200`, and `POST` a key on
each button press (and a touch on each tap, with a touchscreen).
