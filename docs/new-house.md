# Starting a house config

This guide goes from an empty folder to a running display.
The result is a small set of YAML files in a git repository of your own, separate from mfdhome.
Keep that repository private, because it describes your house.

You need a computer with Python 3.14, pipx and git that can reach Home Assistant.

## 1. Install mfdhome

```bash
pipx install "git+https://github.com/mattkab2/MfdHome@v<version>"
```

If pipx uses an older Python, add `--python python3.14`.

Use the [latest release](https://github.com/mattkab2/MfdHome/tags).
Once you have the add-on, keep both on the same version, so that a config that passes the check here also loads there.

## 2. Copy the starter config

```bash
git clone --depth 1 https://github.com/mattkab2/MfdHome /tmp/mfdhome
mkdir -p ~/house/config ~/house/fixtures && cd ~/house && git init -b main
cp -r /tmp/mfdhome/examples/starter/. config/
printf '.env\n' > .gitignore
```

The starter has one tablet with three pages: the alerts, a power page, and the alert log.
It includes a file of made-up states, so you can run it straight away:

```bash
mfdhome serve config --states config/states.json
```

Open `http://localhost:8099/` and choose the tablet.
PREV and NEXT step through the pages.

## 3. Use your own entities

Create a file named `.env` in `~/house`, with Home Assistant's address and a long-lived access token from your Home Assistant profile page:

```
HA_URL=http://homeassistant.local:8123
HA_TOKEN=...
```

Then save your house's current states:

```bash
mfdhome dump-states -o fixtures/house.json --scrub
```

This file lists the entity ids to choose from, and lets you work without Home Assistant.
`--scrub` drops people, locations and friendly names, but entity ids remain, so commit the file only to your private repository.

Replace the entity ids in `config/` with yours.
Three things often need attention:

- **Signs:** the starter expects grid power to be positive when importing, and battery power to be positive when charging. If a sensor is the other way round, bind it with `{entity: sensor.x, scale: -1}`.
- **Units:** `scale` and `unit` convert a reading, as in `{entity: sensor.x, scale: 1000, unit: W}`.
- **Stale limits:** the starter's `defs.yaml` marks the battery as missing when nothing from it changes for 5 minutes. List your own entities there, or remove `stale_after`. [Stale data](config/defs.md#stale-data) explains which entities suit a limit.

[entities.md](entities.md) describes the entities that each kind of equipment usually has.

## 4. Check it

```bash
mfdhome check config --states fixtures/house.json
```

This reports mistakes with their file and line, and any entity that isn't in the dump.
To look at the pages with your own values:

```bash
mfdhome serve config --states fixtures/house.json
```

Without `--states`, the same command shows live values from Home Assistant.

## 5. Add to it

`mfdhome edit config` opens a [config builder](running.md#edit), which draws a page while you edit its YAML.

[The configuration reference](config/README.md) covers every option, and starts with how the parts fit together.
The complete example house in [`examples/config/`](../examples/config/) has electrical, water, HVAC, security and network pages to copy from.

These are the usual next steps:

| To add | See |
|---|---|
| A page | [Pages](config/pages.md) and the [symbols](config/symbols.md) |
| An alert | [Alerts](config/alerts.md), and [Choosing a severity](config/alerts.md#choosing-a-severity) |
| A display | [Displays](config/displays.md) |
| An e-paper panel | [e-paper.md](e-paper.md) |
| A color LCD that has no browser | [lcd.md](lcd.md) |

A [scenario](scenarios.md) lets you see how an alert behaves before you depend on it.

## 6. Put it into service

1. Commit `~/house` and push it to a private repository, such as one on GitHub.
2. Install the Home Assistant add-on and give it access to that repository, as described in [addon/DOCS.md](../addon/DOCS.md).
3. Open `http://homeassistant.local:8099/display/tablet` on the tablet.

From then on, run `mfdhome check` and push to change the displays.
The add-on pulls the repository every 5 minutes, and a change appears within about a minute of the pull.

Without the add-on, run the [standalone image](running.md#standalone-image), or `mfdhome serve` on any host.
