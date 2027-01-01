# Displays

`displays.yaml` lists the physical displays in the house:

```yaml
displays:
  workshop:                          # http://<server>:8099/display/workshop
    theme: lcd
    size: [1280, 800]
    pages: [status, electrical, log]
  hallway:
    theme: mirror
    size: [1920, 1080]
    home: electrical                 # one page, and no keys
  main_floor:
    theme: eink_gray
    size: [1872, 1404]
    pages: [status, electrical, log]
    panel: gray16                    # e-paper
    refresh: 5m
```

| Key | Meaning |
|---|---|
| `theme` | `lcd`, `mirror`, `eink_mono`, `eink_gray` or `eink_color` |
| `size` | Width and height in pixels; with a `panel`, the size of the image |
| `pages` | The pages a viewer can select |
| `home` | The page shown first; default the first of `pages`. Without `pages`, the display stays on this page. |
| `alerts_page` | The page that the ALERTS key opens; default `home` |
| `average` | Show measurements [averaged](#averaging) over this window, at most `1h` |
| `attention` | How a browser display marks an unacknowledged alert: `flash` (default for `lcd`) or `pulse` (default for `mirror`). A display with a `panel` always draws a ring. |
| `panel`, `refresh` | Only for a device that fetches images: [e-paper](#e-paper-panels) or a [color LCD](#color-lcds-without-a-browser) |

A display stays on its page until a viewer selects another.
Give each device a display of its own, even when two are identical.
The selected page, the lock and the places that react to touch belong to the display, so two devices that shared one would change each other's page.
[running.md](../running.md#serving-displays) describes how to connect a browser to the server.

## Soft keys

A display with more than one page has four keys along its bottom edge, on either side of the alert banner:

```
alerts page:    [◀ PREV][ ACK ]    banner   [ LOCK  ][NEXT ▶]
log pages:      [◀ PREV][▲ PG UP]  banner   [▼ PG DN][NEXT ▶]
other pages:    [◀ PREV][ALERTS]   banner   [ LOCK  ][NEXT ▶]
```

| Key | Action |
|---|---|
| PREV, NEXT | Step through `pages`, wrapping around |
| ALERTS | Open `alerts_page`. The key lights while an alert needs acknowledging. |
| ACK | Acknowledge the alert that the banner names |
| LOCK | Ignore every key and tap except LOCK, until it is pressed again |
| PG UP, PG DN | Show newer or older log entries (the newest are at the top) |

An alert can also be acknowledged by tapping the banner or its tile.
A display starts unlocked after the server restarts.

### Strip charts

A strip chart shows the recent readings behind an alert, with its limits and the times it was raised, acknowledged and cleared.
There are two ways to open one:

- **Tap the alert's tile** in an alert panel or a band. The first tap acknowledges the alert, and a tap with nothing left to acknowledge opens the chart.
- **Tap a row of the alert log.** The chart is centered on the time of that row, and nothing is acknowledged.

The [instances](alerts.md#alerts-with-instances) of an alert open together, each with a chart of its own.
Their shared tile starts with the most urgent one that is lit, and otherwise with the one that was raised last.
A lit instance has its own tile, which starts with that instance.
PG DN then goes on to the others, and from the last one back to the first. The top right shows which one this is, such as `ALERT 2/5`.

A system's tile and the banner don't open charts, and a locked display ignores the tap.
While a chart is open, the keys are its own, also on a display that otherwise has none:

```
[◀ BACK][▲ PG UP]  banner   [▼ PG DN][SPAN 6H]
```

| Key | What it does |
|---|---|
| BACK | Close the chart |
| PG UP, PG DN | Turn to the alert's other readings when they don't all fit, and then to the next or previous instance. The top right shows the page, such as `PAGE 1/2`. |
| SPAN | Show 1, 6 or 24 hours, in turn |

A chart stays open until BACK is pressed.
It is updated at the display's `refresh`, and at most every 30 seconds.

The readings come from Home Assistant's recorder, so an entity that the recorder excludes has no data.
[Running mfdhome](../running.md#strip-charts) explains what the drawing shows, and how to draw a chart as an image file.

## Taller displays

Pages are usually 5:3, while some displays are closer to square.
On a taller display the page stays at the top, the keys move to the bottom edge, and a band of alert tiles fills the space between.
A display that is only slightly taller, or is wider, shows the page centered with margins.

The band shows the systems in the page's `annunciator` list.
Each row has eight slots, for the plate of a system followed by its tiles.
A system starts a new row while there are rows to spare, and a short one otherwise shares a row.
Lit tiles come first, with the worst leading, followed by dark ones in the order of `alerts.yaml`.
When there isn't room for every tile, dark ones are dropped from the end, and lit ones that don't fit are counted on a `+N` tile.
For this reason, put the least informative alerts of a system last in `alerts.yaml`.

A page without `annunciator` has no band.

## Averaging

A display that redraws every few minutes would otherwise hold a passing spike until its next refresh.
An averaging window avoids this, by showing the mean of each measurement over the window that ends now.
E-paper panels average over their `refresh` by default, and other displays are live unless `average` is set.
`average: 0` makes an e-paper panel live.

Only entities with `state_class: measurement` are averaged.
Totals, attributes and states such as `on` are shown as they are now, and an entity with no data now shows no data.
[`average` in `defs.yaml`](defs.md#averaging-overrides) changes this for a single entity.

An element's status is judged on the averaged value, so that its color matches the number beside it.
Alerts always use live readings.

## E-paper panels

A display with `panel` is a device that fetches images from the server, instead of a browser.
For e-paper, `panel` names the colors the device can show, and the theme must use only those:

| `panel` | Colors | Themes |
|---|---|---|
| `mono` | Black and white | `eink_mono` |
| `gray4` | 4 grays | `eink_mono`, `eink_gray` |
| `gray16` | 16 grays | `eink_mono`, `eink_gray` |
| `spectra6` | Black, white, red, yellow, blue and green | `eink_mono`, `eink_color` |

`eink_gray` differs from `eink_mono` in drawing walls, cabinets and unlit tiles in gray, so that they recede.

`refresh` is how often the image is redrawn when only measurements have changed (default `5m`, at least `10s`).
A change to an alert, a key press, or a new state such as an open door is redrawn at the device's next poll. [e-paper.md](../e-paper.md#when-the-image-changes) has the full list.
Choose a longer `refresh` for a color panel, which takes 15 to 30 s to redraw.

The key labels are drawn along the bottom edge, so hardware buttons can be mounted beneath them.
[e-paper.md](../e-paper.md) covers the device side, with a complete ESPHome example.

## Color LCDs without a browser

`panel: rgb` is for a device with a color LCD that can't run a browser, such as an ESP32 with a touch screen.
It shows any color, so it takes any theme, and `lcd` is the one made for it:

```yaml
displays:
  door:
    theme: lcd
    size: [800, 480]
    home: security
    panel: rgb
    refresh: 1s
```

`refresh` is how often the image is redrawn when only measurements have changed (default `5s`, at least `1s`).
Readings are live unless `average` is set.
A shorter `refresh` costs the server more, because it draws the page again each time.

[lcd.md](../lcd.md) covers the device side.
