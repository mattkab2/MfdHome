# mfdhome

mfdhome draws status pages for a house from [Home Assistant](https://www.home-assistant.io/), in the style of the multifunction displays (MFDs) in an aircraft.
Each page is a schematic of one system, such as electrical, water, HVAC, security or the network.
An alert panel and a log show what needs attention.

You define a page once in YAML, and it renders on several kinds of display:

| Display | Theme | Notes |
|---|---|---|
| A tablet in a kiosk browser | `lcd` | Live, with touch soft keys |
| A monitor behind a two-way mirror | `mirror` | Thin, bright lines on pure black |
| An e-paper panel, on an ESP32 or a Raspberry Pi | `eink_mono`, `eink_gray`, `eink_color` | Images in the panel's own colors, with averaged readings |
| A color LCD on a device without a browser, such as an ESP32 | `lcd` | Full-color images, redrawn as often as every second |

Status looks the same on all of them.
On color displays, aqua is normal, yellow is caution, red is warning, blue is flowing, and gray is missing data.
Lines also show status by their pattern, so it can be read on a panel with no color.

A caution or warning stays lit until someone acknowledges it, and one acknowledgement counts for the whole house.
The displays only show the house, and never switch anything in it.

## Quick start

```bash
poetry install
poetry run mfdhome check examples/config
poetry run mfdhome serve examples/config --scenario examples/scenarios/grid_outage.yaml
```

Then open `http://localhost:8099/`.
This replays a grid outage in an example house, and needs no Home Assistant.

## Documentation

To set up your own house, start with [docs/new-house.md](docs/new-house.md).

| Doc | For |
|---|---|
| [docs/new-house.md](docs/new-house.md) | Starting a house config, from the starter to a running display |
| [docs/config/](docs/config/README.md) | The configuration reference: pages, symbols, alerts, displays and shared definitions |
| [docs/entities.md](docs/entities.md) | The Home Assistant entities that the examples expect |
| [addon/DOCS.md](addon/DOCS.md) | Installing the Home Assistant add-on |
| [docs/running.md](docs/running.md) | Commands, the display server and the standalone image |
| [docs/scenarios.md](docs/scenarios.md) | Working without Home Assistant, testing alerts, recordings and demos |
| [docs/e-paper.md](docs/e-paper.md) | E-paper panels, with an ESPHome example |
| [docs/lcd.md](docs/lcd.md) | Color LCDs on devices without a browser |
| [docs/upgrading.md](docs/upgrading.md) | What to change in a config when a release breaks the format |
| [addon/CHANGELOG.md](addon/CHANGELOG.md) | What changed in each release |
| [docs/releasing.md](docs/releasing.md) | For maintainers: making a release |

Keep your house's config in a repository of its own.
`examples/starter/` is a minimal config to copy, and `examples/config/` is a complete example house.

## License

MIT, see [LICENSE](LICENSE). The bundled DejaVu Sans Mono font has its own
license in `src/mfdhome/fonts/`.
