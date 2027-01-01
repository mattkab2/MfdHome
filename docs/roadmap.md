# Roadmap

This page lists what is planned after 1.0, and the policy for the config format.
The [changelog](../addon/CHANGELOG.md) lists what each release added.

1.0 means that friends of the owner can install and test mfdhome.
The add-on hasn't yet been installed on a new Home Assistant, so a friend's install is the first test of that.

## The config format is frozen

Since 1.0, new releases add keys and keep old configs loading (decided 2026-12-15).
Keeping development moving still comes first, so a later release may break the format when holding a change back would stall it.
Any break gets a note in the changelog and an entry in [upgrading.md](upgrading.md).

## Later

### Planned for 1.x

**Strip charts for alerts.** A strip chart shows the Home Assistant data behind an alert, so that a viewer can see how a reading reached its limit.
A viewer opens a chart by hand, and an alert never opens one by itself.
The design below was settled on 2026-12-29.
All three steps are done, and [a display can open a chart](config/displays.md#strip-charts).

*Opening a chart*

- **Alert tiles:** the first tap acknowledges the alert, as it does now. A tap on a tile with nothing left to acknowledge opens the chart. Advisories follow the same rule, or open on the first tap if that is simpler. The server decides what a tap means, so an e-paper panel needs no new firmware.
- **Shared tiles:** the dark tile of an alert with several instances opens the chart of one, and page up and page down go on to the charts of the others. Active alerts come first by urgency, then the others by how recently they were raised. Once an instance is lit it has a tile of its own, which opens its chart first and leads to the others the same way.
- **Log rows:** a tap on a row in the alert log opens the chart at the time of that event. This also reaches alerts that have cleared, and works without acknowledging. A row is large enough for a finger on a 10.3-inch panel (tried 2027-01-01).
- **What stays the same:** the banner only acknowledges, system tiles don't open charts, and a locked display ignores the tap. A display without touch can't open a chart.

*Time*

- **Position:** the chart of an active alert ends at the present. One opened from the log is centered on its event, and one for a cleared alert on when it was last raised. An alert that was never raised ends at the present, which shows how close the reading is to its limit. Each chart of a shared tile is positioned for its own alert.
- **Span:** 1, 6 or 24 hours to begin with. Longer spans can follow, up to what Home Assistant's recorder holds (10 days by default). Long-term statistics are left out, because they are hourly and would hide a short spike.
- **Updates:** an open chart redraws at the display's `refresh`.

*Keys*

While a chart is open, the four keys are back, page up, page down and span (decided 2026-12-31).
The pages hold the strips that didn't fit.
On a shared tile, page down goes on from the last page of one alert's chart to the next alert's chart, and from the last alert back to the first. Page up does the reverse. The span stays the same from one chart to the next, and the title shows which of the alerts it is.
A chart stays open until back is pressed, without a timeout.

*Drawing*

- **Strips:** each value that the alert's conditions test gets a strip of its own, so traces never have to be told apart by color. A value that is only compared with is drawn as the limit, without a strip. Numbers are drawn as traces, and states such as `on` as bands.
- **Limits:** each limit is drawn on the strip of the value it tests, including those of the alert's levels and its `clear` condition. A limit that follows another value is drawn from that value's history, with its scale and offset.
- **Events:** marks show when the alert was raised, escalated, cleared and acknowledged, from mfdhome's own history. The time between crossing the limit and raising the alert is shaded, because otherwise the hold time looks like a mistake.
- **Missing data:** `unavailable` is a marked gap. A condition with `older_than` tests a timestamp, so its strip plots the age.
- **Thinning:** when there are more points than pixels, each interval keeps its minimum and maximum, so that the spike that raised an alert stays visible.

*Data*

- **Source:** the server reads Home Assistant's recorder when a chart is opened, and mfdhome keeps no copy. It passes the data to render with the states, so that render stays pure and charts work on every display.
- **Waiting:** a chart can't be rendered ahead like a page, so it needs a "loading" and a "no data" state.
- **Failures:** a history request has a timeout and its own error handling, and can't close the connection to Home Assistant.
- **Cost:** running an alert over 50,000 readings took 1.5 s on a Raspberry Pi 5 (2027-01-01). The server logs how long it takes to fetch, read and draw every chart.
- **Other sources:** with a scenario or a states file, a chart shows what the states were since the server started.

*Order of work*

1. **Render one alert** with an option of `mfdhome render`, to settle how a chart looks. Done 2026-12-31.
2. **Open and close charts** on a display, with the keys. Done 2026-12-31.
3. **Page through the alerts** of a shared tile, one chart each. Done 2027-01-01.

A chart of any reading on a page, not only those behind an alert, is a stretch goal.

**An example for color LCD devices.** The server side is done: [`panel: rgb`](lcd.md) serves full-color images to a device that can't run a browser.
An ESPHome configuration for such a device is still to come.

- **Example:** the page as an LVGL image, beside controls of the device's own. A failed fetch marks only the image OFFLINE, and touches on it go to the touch route.
- **To measure first:** the time from a change or a key press to the screen, and how long a fetch and a decode hold up the device's main loop. Controls on the same device would stall for that long.

### Ideas

None of these is scheduled.

**Config**
- A rate derived from a running total, for counters that are only displayed. A counter that an alert uses gets a Home Assistant helper instead.
- Group layouts that adapt, such as wrapping at a width, in addition to the fixed grid.
- `mirror` for user-defined glyphs.

**Displays**
- Flow animation that moves only the arrows.
- Hardware buttons for the mirror.
- Tuning line patterns on the E1003 panel: `hatch_spacing`, dot spacing and `core_inset`.
