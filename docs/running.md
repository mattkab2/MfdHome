# Running mfdhome

This page covers the commands, serving displays to the house, and the standalone container image.
Two related topics have their own pages: [scenarios.md](scenarios.md) for working without Home Assistant, and [e-paper.md](e-paper.md) for e-paper panels.
To run mfdhome as a Home Assistant add-on, see [addon/DOCS.md](../addon/DOCS.md) instead.

## Setup

Install a release to work on a house config:

```bash
pipx install "git+https://github.com/mattkab2/MfdHome@v<version>"
```

To work on mfdhome itself, clone the repository and run `poetry install`.
Each command is then `poetry run mfdhome ...`.

Commands that read Home Assistant need its address and a long-lived access token.
Set them in the environment, or in a file named `.env` in the current directory:

```
HA_URL=http://homeassistant.local:8123
HA_TOKEN=...
```

A variable set in the environment takes precedence over `.env`.
Keep `.env` out of git.
The token is only sent to Home Assistant, and is never logged or passed to a display.

## Commands

`CONFIG` is the directory that holds the house config.

| Command | What it does |
|---|---|
| [`check CONFIG`](#check) | Reports every problem in a config, with its file and line |
| [`edit CONFIG`](#edit) | Edits the pages in a browser, beside a drawing of them |
| [`render CONFIG DISPLAY`](#render) | Draws one display to an image file |
| [`serve CONFIG`](#serving-displays) | Runs the live display server |
| [`dump-states`](#dump-states) | Saves Home Assistant's current states to a file |
| [`dump-history CONFIG ALERT`](#strip-charts) | Saves the recent history of what an alert reads, for a strip chart |
| `alerts CONFIG` | Prints every alert as a Markdown table, by system; `-o` names a file |
| [`simulate CONFIG FILE`](scenarios.md#testing-alerts) | Runs a scenario through the alerts and prints what happens |
| [`record CONFIG FILE`](scenarios.md#recording) | Plays a scenario to PNG frames and an animated GIF |
| [`relay HOST`](scenarios.md#taking-an-e-paper-panel-along) | Forwards this machine's port 8099 to another mfdhome server |
| `addon` | What the add-on and the [standalone image](#standalone-image) run |

`mfdhome COMMAND --help` lists every option.
Put `-v` before the command for debug logging.

### check

`check` exits with an error if the config doesn't load.
It also prints warnings, such as a flow arrow hidden under a group's frame, which don't make it fail.

| Option | Also reports |
|---|---|
| `--ha` | Entities that don't exist in Home Assistant, and where each is used |
| `--states FILE` | The same, against a saved states file |
| `--placeholders` | The entities listed as [placeholders](config/defs.md#placeholders), and where each is used |

### edit

`edit` opens a config builder at `http://localhost:8098/`, with a page's YAML on the left and a drawing of it on the right.
The drawing follows the text as you type.
When the page has errors, they are listed below, and the last good drawing stays up, dimmed. Click an error to go to its line.

Drag an element in the drawing to move it, and click it to select it and find its YAML.
Dots mark the points that can be dragged on their own: nodes, the bends and free ends of lines, and the corners of rooms and walls.
Items in a group move with it, because its grid places them.
A drag snaps to multiples of 10, or to whole units while Shift is held, and Ctrl+Z in the text undoes it.
A direction you barely move in keeps its value, so that aligned elements stay aligned.
The shaded strip at the bottom is reserved for the banner and the soft keys.

These keys act on the selected element, after a click in the drawing:

| Key | Does |
|---|---|
| Arrow keys | Move it by 1 unit, or by 10 with Shift. A room or wall moves whole. |
| Delete | Deletes it with the lines that end on it. An enclosure left empty goes too. Comments around it stay, so check whether they still apply. |
| Ctrl+D | Adds a copy at the end of the YAML, with an id of its own. Lines and enclosures can't be copied, because what they join or contain places them. |
| Ctrl+Z | Undoes the last change, as in the text |
| Escape | Selects nothing |

**Add...** puts a new element of the chosen type in the middle of the page and at the end of the YAML.
Its main channels are bound to `sensor.todo`, to be replaced by an entity of yours.
An enclosure has to be written in the text, because it needs the elements it contains.
To draw a line, press **Connect** and click the two ports or nodes it joins.

To route a line around something, pull one of its straight stretches sideways, and the builder writes the bends in `via`.
A stretch pulled level with the one beside it joins it, which removes the bends between them.
Double-click a bend's dot to remove only that bend. Moving an element also moves the bends next to it, so that its lines stay straight.
The builder doesn't route lines around symbols by itself.

Tab completes the word before the cursor, and pressing it again tries the next match shown below the text.
A match can also contain the word, so `grid` finds `sensor.house_grid_power`.
The matches are what fits at the cursor: for example, entities in a `bind`, ports after `to`, and the symbol's own names in its `params`.
An entity is shown with its state when the builder started.
Where the builder can't tell what fits, it suggests every word it knows.

A drag or an added element writes the page's YAML again.
Comments and the order of keys stay, but an element in `{...}` that spans several lines is joined into one, so write a long element with one key per line.

The builder reads Home Assistant's states once, when it starts, so that pages show real values.
`--states FILE` uses a saved states file instead, and without either, every value is drawn as missing.

**Save** writes the page's file in `CONFIG/pages/`.
It refuses a page with errors, and one whose file has changed since the builder read it. Reload the browser page to read the files again.
A new page appears on a display once you add it to `pages` in [`displays.yaml`](config/displays.md).

The builder only edits pages. It reads `defs.yaml` and `alerts.yaml` again for each drawing, so you can edit those beside it.
It only accepts connections from the same computer. `--port` changes its port.

### dump-states

`mfdhome dump-states -o house.json --scrub` saves the states that `check`, `edit`, `render` and `serve` can later use in place of Home Assistant.

`--scrub` drops people, locations and cameras, and keeps only the attributes that pages read, such as units and setpoints.
Entity ids and states are kept, so look through the file before you share it.
`--config CONFIG` adds the [statistics](config/values.md#statistics) that the config reads.

### render

`render` writes a PNG for a display with a `panel` and an SVG for any other.
`--page` picks a page, and `-o` names the file.

Without `--states FILE`, every value is drawn as missing.
A states file is rendered as of its newest report, so an old file doesn't look stale.
`--now TIME`, in ISO 8601 form, renders as of another time.

### Strip charts

A strip chart shows the readings behind an alert, so that you can see how they reached its limits.
[A tap on a display](config/displays.md#strip-charts) opens one. These two commands draw one as an image:

```bash
mfdhome dump-history CONFIG freezer_warm --span 24h -o history.json
mfdhome render CONFIG workshop --chart freezer_warm --history history.json --span 6h
```

`dump-history` reads Home Assistant's recorder, which keeps 10 days by default, and takes several alerts at once.
An instance of an alert is named `ALERT.INSTANCE`, such as `door_open.front`.
The file holds the names and the activity of your house, so keep it private.

Each value that the alert's conditions test has a strip of its own.
A number is a trace with its limits dashed across it, and a state is a band, filled while it meets the alert's condition.
A value that is only compared with, such as a setpoint, is drawn as the limit on the other value's strip.
A dotted line marks missing data.

The bar at the top shows when the alert was raised and cleared, and the shading shows how long its condition had to hold first.
On a display these times come from the alert history. `render` works them out by running the alert over the history file, so it can't show acknowledgements.
`--chart-page 2` draws the readings that didn't fit on the first page.
An alert that was already active when the history starts has no known beginning, and its bar reads ACTIVE.

The chart ends at the present if the alert is active or was never raised in the history.
Otherwise it is centered on the last time the alert was raised.
`--now TIME` draws the chart as it would have looked at that time.

## Serving displays

```bash
mfdhome serve CONFIG
```

Each display in `displays.yaml` is served at `http://<server>:8099/display/<id>`, which you open in the display's kiosk browser.
The root page, `/`, lists them all.
`--port` changes the port, and the environment variable `MFD_CONFIG` can replace the argument.

A display updates within a fraction of a second of a change in Home Assistant.
If Home Assistant can't be reached, every value is shown as missing and alerts are frozen until it returns.
If the display itself loses the server, it shows OFFLINE.

### Access

Only serve on your local network.
If `MFD_DISPLAY_TOKEN` is set, every URL also needs `?token=<value>`, which you include in each kiosk's URL.

### Saved data

The server keeps two files, so that alerts survive a restart:

| File | Holds | Option |
|---|---|---|
| `var/board.json` | Which alerts are latched or acknowledged | `--board` |
| `var/history.jsonl` | The alert history, one JSON event per line | `--history` |

History is kept for 14 days, or for `--history-days`.

### Config changes

The server checks the config's files every 30 s.
It reloads them once they have changed and then stayed the same for one check.
Alerts, history, hold times and each display's page and lock carry over.

A config that doesn't load is logged, and the previous one stays in service.
At startup there is no previous one, so every display shows a CONFIG ERROR page that lists the problems, until a config loads.
Alerts are frozen in the meantime.
If `displays.yaml` itself doesn't load, there are no displays to show the page on, so look at `/` or the log.

### Alert events

With `--events`, the server fires an `mfdhome_alert` event in Home Assistant for every alert that is raised, escalated, cleared or acknowledged.
mfdhome sends no notifications itself, so an automation has to turn these events into them.
[`examples/ha/notify.yaml`](../examples/ha/notify.yaml) is a package that sends them to a phone according to severity.

The add-on and the standalone image always use `--events`.
Only one server in the house should, because a second would send every notification twice.

| Field | Value |
|---|---|
| `kind` | `raised`, `escalated`, `cleared` or `acked` |
| `alert` | The alert's id, such as `grid_lost` or `leak.bsm` |
| `system` | Its system |
| `severity` | The severity shown |
| `message`, `short` | Its texts at that severity |
| `life_safety` | Whether the alert is marked so |
| `by` | The display that acknowledged it |
| `at` | The time, in ISO 8601 form |

Firing events needs a token that belongs to an administrator, and a refusal is logged.
Alerts can still be acknowledged while Home Assistant is unreachable.
Those events are fired when it returns, up to the newest 100, but a restart loses them.

## Standalone image

The image is for Home Assistant in plain Docker, or for a separate host.
Build it from this repository:

```bash
podman build -t mfdhome .           # or docker
podman run -p 8099:8099 -e TZ=America/New_York \
    -e HA_URL=http://192.168.1.10:8123 -e HA_TOKEN=... \
    -v ./house/config:/config:ro -v mfdhome-data:/data mfdhome
```

On a host with SELinux, such as Fedora, the container can't read the config until you add `z` to its mount: `./house/config:/config:ro,z`.

| Mount or variable | Use |
|---|---|
| `/config` | The house config, reloaded when it changes |
| `/data` | The board and history |
| `TZ` | The time zone of the log and the e-paper stamp; default UTC |
| `HA_URL`, `HA_TOKEN` | Home Assistant. Give its address, since `homeassistant.local` usually doesn't resolve in a container. |
| `MFD_DISPLAY_TOKEN` | Optional [display token](#access) |

The image can also pull the config from a git repository, as the add-on does.
Write the [add-on's options](../addon/DOCS.md#options) to `/data/options.json`, and mount `/config` as writable.

To see the example house, run `podman run -p 8099:8099 mfdhome mfdhome serve --demo`.
