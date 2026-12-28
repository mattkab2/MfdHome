# Color LCDs without a browser

A color LCD on a device that can't run a browser, such as an ESP32 with a touch screen, shows a page as an image that it fetches from the server.
The page can fill the screen, or sit beside controls that the device draws itself.
A tablet or a monitor with a browser doesn't need this, because its page is [served live](running.md#serving-displays).

First add the display to `displays.yaml` with `panel: rgb`, as described in [Displays](config/displays.md#color-lcds-without-a-browser).
To see its layout without a device, render it to a PNG:

```bash
mfdhome render CONFIG door --states house.json --page security
```

## Fetching the image

The [routes](e-paper.md#routes) are the same as for an e-paper panel, and so is [what the device should do](e-paper.md#what-the-device-should-do), except that it polls faster.
The device sends the ETag of its last image, and the server answers `304 Not Modified` while nothing has changed.

Poll at least as often as the display's `refresh`.
A changed reading can be as old as the `refresh` and one poll together, while an alert, a key press or a new state such as an open door is in the answer to the next poll.

The server renders a page when the device asks for it, and doesn't render the pages behind the keys in advance as it does for e-paper.
The device should therefore show at once that it felt a touch, such as with a mark where the finger is, and then fetch the page.

## Load on the server

At a `refresh` of 1 s, one display takes at most this share of one core on a Raspberry Pi 5, which has four.
It was measured with the pages of a real house, while every reading changed every second (2026-12-28):

| Size | PNG | QOI |
|---|---|---|
| 800 x 480 | 15% | 22% |
| 1024 x 600 | 19% | 28% |

The share falls in proportion to a longer `refresh`, and it adds up over several displays.
A page on which nothing has changed takes 1 to 2%, because the server doesn't draw it again as an image.
A new page, such as after a key press, is ready in 0.1 to 0.3 s.

## Showing alerts

An image can't flash, so an alert that needs acknowledging has a ring around its tile.
The banner is filled until its alert is acknowledged, and outlined after that.
The banner is part of every image and can't be turned off.

## Touch

Send a touch on the image to the touch route, in pixels from the top left corner of the image.
A touch on a soft key presses it, and one on an alert tile or the banner acknowledges it, so the device doesn't need to know where they are.
If the image doesn't start at the corner of the screen, subtract its position first.

The keys and the banner are 40 units tall by default, which is 32 pixels on an 800 x 480 display.
That is small for a finger.
Taller keys can be set for the whole house in [`style`](config/defs.md#style), or the device can draw larger buttons of its own that use the key route.

## Controls beside the page

A control that the device draws, such as a button that arms an alarm, must talk to Home Assistant directly.
It then keeps working when mfdhome is down.
For the same reason, take any state that the controls depend on from Home Assistant and not from the image, which can be out of date.

When a fetch fails, mark only the image as offline.
