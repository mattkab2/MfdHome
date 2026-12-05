# mfdhome

House status pages for [Home Assistant](https://www.home-assistant.io/), drawn
as multifunction-display (MFD) schematics: P&ID and avionics-style pages for
the electrical system, water, HVAC, the network and security, with an
annunciator panel and an alert log. They're not dashboards.

You define a page once in YAML. It then renders to several kinds of display:

| Display | Theme | Notes |
|---|---|---|
| A tablet in a kiosk browser | `lcd` | Live, with touch soft keys |
| A two-way mirror over a monitor | `mirror` | Pure black, thin bright lines |
| An e-paper panel (ESPHome or a Pi) | `eink_mono`, `eink_gray`, `eink_color` | PNG or QOI snapshots in the panel's own colors, with readings averaged over its refresh interval |

Status reads the same way on every display, using the Gruvbox palette: aqua is
normal, yellow is caution, red is warning, blue means flowing, and gray dotted
means no data. Lines also carry status in their pattern, so it survives a
one-color e-paper panel.

Cautions and warnings latch until someone acknowledges them, and one
acknowledgement clears them for the whole house. Every alert is also written
to a history log.

## Quick start

```bash
poetry install
poetry run mfdhome check examples/config
poetry run mfdhome serve examples/config --scenario examples/scenarios/grid_outage.yaml
```

Then open `http://localhost:8099/`. The scenario replays a grid outage with
no Home Assistant needed.

## Documentation

- [docs/running.md](docs/running.md): the commands, connecting to Home Assistant, and serving displays
- [docs/page-schema.md](docs/page-schema.md): the page, alert and display file formats
- [docs/entities.md](docs/entities.md): the Home Assistant entities the examples expect
- [addon/DOCS.md](addon/DOCS.md): installing as a Home Assistant add-on; the [Dockerfile](Dockerfile) header covers running the image on its own

Keep your own house's configuration in a separate repository; `examples/` is a
generic starting point.

## Releasing and updating the add-on

The add-on never runs `develop` or `main` directly. Home Assistant sees the
version in `addon/config.yaml` on `main`, and the Supervisor builds the release
tagged `v<version>` on the device. Library work collects on `develop` (pull
requests only) until a release.

1. **Bump.** On a `release/<version>` branch off `develop`, set the version in
   four places: `pyproject.toml`, `addon/config.yaml`, `BUILD_VERSION` in
   `addon/Dockerfile`, and the heading in `addon/CHANGELOG.md` (drop
   "unreleased"). Run `poetry run pytest`, `poetry run ruff check .` and
   `poetry run mypy src`.
2. **Merge.** Open a pull request from the release branch into `main` and merge
   it with a merge commit. Open a second one into `develop`, so both branches
   carry the bump.
3. **Tag the merge commit on `main`,** straight away, because the Supervisor
   clones the tag as soon as an update is started:

   ```bash
   git fetch origin
   git tag -a v<version> -m "mfdhome <version>" origin/main
   git push origin v<version>
   ```

4. **Update in Home Assistant.** Go to **Settings → Apps → App store**, open
   the **⋮** menu and choose **Check for updates**. Then open **MFD Home** and
   choose **Update**. The image rebuilds on the device, which takes a few
   minutes on a Raspberry Pi 5. The add-on then restarts and pulls the house
   config again.
5. **Check it.** Read the add-on's **Log** tab, then open
   `http://homeassistant.local:8099/`.

If a release changes the config format (the changelog says so), the old add-on
rejects the new format and the new one rejects the old. So update the add-on
first, then push the config changes and restart the add-on. The displays are
blank between the two steps.

Merge only releases into `main`. Anything else merged there reaches the
device at the next release without having gone through `develop`.

## License

MIT, see [LICENSE](LICENSE). The bundled DejaVu Sans Mono font has its own
license in `src/mfdhome/fonts/`.
