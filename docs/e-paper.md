# E-paper panels

An e-paper panel fetches an image from the server on a timer, where a tablet keeps a live page open.
Any device that can make HTTP requests will work, such as an ESP32 or a Raspberry Pi.
First add the panel to `displays.yaml`, as described in [Displays](config/displays.md#e-paper-panels).

To see its layout without a device:

```bash
mfdhome render CONFIG main_floor --states house.json --page electrical
```

## Routes

| Route | What it does |
|---|---|
| `GET /display/<id>.png` | The current page, at the panel's own size and in its own colors |
| `GET /display/<id>.qoi` | The same image as QOI, which is about three times larger but much faster to decode. Prefer it on an ESP32. |
| `POST /display/<id>/key/<1-4>` | Presses a [soft key](config/displays.md#soft-keys), numbered from left to right |
| `POST /display/<id>/touch/<x>/<y>` | Touches the image at that pixel. A touch on an alert tile or the banner acknowledges it, one on a drawn soft key presses that key, and one on an acknowledged tile or a log row opens a [strip chart](config/displays.md#strip-charts). Any other does nothing. |

Each route takes `?token=...` when the server has a [display token](running.md#access).
A locked display ignores keys and touches, except for the LOCK key.

## What the device should do

1. **Poll often**, such as every 30 s. The server decides when the image changes, so polling often doesn't cause extra redraws.
2. **Send the ETag.** Every image has one. When the device returns it in `If-None-Match`, the server answers `304 Not Modified` while the image is the same, and the device draws nothing.
3. **Fetch again after a key press or a touch**, to show its result at once.
4. **Show when a fetch fails.** A frozen image otherwise looks the same as a quiet house.

A device with a touch screen can send every touch to the touch route, and the server finds the key.
The example below handles touches on the keys itself instead, so that the pressed key turns black at once.

On a device without one, mount hardware buttons beneath the labels along the bottom of the image.
The labels change with the page, so a button only has to send its position.

The server holds back an image by up to 10 s while it loads a strip chart, so that the panel doesn't have to draw a page that says LOADING first.
Give the request a longer timeout than that, such as 15 s.

## When the image changes

The server sends the same image until one of these happens:

- The display's `refresh` has passed.
- An alert, the page or the connection to Home Assistant has changed, or a key was pressed.
- The state of something on the page has changed, such as a door that opened, a furnace that started, or a symbol that turned to caution.
- A line on the page has changed its status, or its flow has started, stopped or reversed, and the image is at least a minute old.

A new alert or an open door therefore reaches the panel within one poll, while ordinary readings redraw it only every few minutes.
Whatever follows a number counts as a reading, such as the fill of a battery or the needle of a gauge.
A door that opens and closes again between two polls isn't shown.
Lines wait for a minute because a rate can hover around the threshold where its arrow appears.
If the device polls less often than about twice the `refresh`, the server logs a warning.

The bottom strip shows the time of the last change.
On a display that shows [averages](config/displays.md#averaging), `AVG 5M` appears above the time, so that nobody takes the numbers for live ones.
After a restart, the averages build up over their first window.

To make keys respond quickly, the server renders the pages that they lead to in advance.

## ESPHome example

[`examples/esphome/`](../examples/esphome/) is a complete configuration for the Seeed reTerminal E1003, which has a 10.3-inch 1872 x 1404 panel with 16 grays, touch and three buttons.
Save `mfd-panel.yaml` and `mfd_framebuffer.h` together in your ESPHome folder.
Its display in `displays.yaml` is:

```yaml
main_floor:
  theme: eink_gray
  size: [1872, 1404]
  pages: [status, electrical, water, hvac, security, network, log]
  panel: gray16
```

The device draws OFFLINE over the page when a fetch fails.
It also reports its battery voltage and Wi-Fi signal to Home Assistant, where an alert on the voltage can show that the panel is running on its battery.

### Speed

A key press reaches the panel in about half a second:

| Step | Time |
|---|---|
| The pressed key turns black | at once |
| Send the key press and request the page, after a 0.1 s pause for the previous step | about 0.25 s |
| Read the page (60 to 140 KB) | 15 to 55 ms |
| Decode it into the framebuffer | 80 to 150 ms |
| Redraw the area that changed | set by the panel |

Keep the following if you adapt the example, since each was measured on the device:

- **Decode into the framebuffer.** `mfd_framebuffer.h` writes the QOI image straight into the display driver's memory. ESPHome's `online_image` takes about 4.5 s for a page of this size, because it stores a decoded copy and then draws it pixel by pixel.
- **Refresh only what changed.** The driver redraws the rectangle around the changed pixels, and cleans the whole panel every `full_update_every` updates.
- **Read the page in one go.** `capture_response` in `http_request` reads a part on each pass of the main loop, which limits it to about 200 KB/s. The example calls `mfd::read_body` instead.
- **Enlarge the Wi-Fi buffers.** `enable_high_performance` raises the TCP window but not the Wi-Fi driver's receive buffers. Pages over about 64 KB then load 3 to 9 times slower, because frames are dropped and sent again. The `sdkconfig_options` in the example fix this.
- **Keep the radio awake** with `power_save_mode: none`. The example assumes USB power.

Other ESPHome panels can use `mfd::decode_qoi`, which writes to any 4-bit framebuffer with the same layout.
