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

**Config builder.** [`mfdhome edit`](running.md#edit) shows a page's YAML beside a live drawing of it.
It is a helper for prototyping pages and adjusting existing ones, so its code stays small, and some clumsiness is accepted.
The YAML text is the only copy of the page, and the drawing comes from the same renderer as the displays.

1. **Preview and save (done):** open or start a page, see the drawing and the errors while typing, and save.
2. **Drag (done):** move symbols, groups, text, nodes, line bends and room corners, on a 10-unit grid that Shift turns off. Clicking an element finds its YAML. The bottom 40 units are marked as reserved.
3. **Add (done):** insert an element from a list of types, with its required channels filled in, and draw a line by clicking two ports. Tab completes the word at the cursor from the entities read at launch, the page's element ids and ports, the symbol types and channels, and the config's keys and fixed values.

4. **Route and complete (done):** pull a line sideways to give it bends, which follow the elements they lead to. Completion offers what fits at the cursor, and entities with their states. Lines aren't routed around symbols, because pages also run them under frames on purpose.
5. **Keys (done):** delete, duplicate and nudge the selected element.

A drag or an added element changes the page through the YAML parser and writes the whole text again.
This keeps comments, but it joins an element in `{...}` that spans several lines into one line, so a long element should have one key per line instead.

It has no forms for bindings, status or flow, because they would repeat the schema.
Shared definitions, alerts and displays are still edited by hand.

**Strip charts for alerts.** A chart of the Home Assistant data behind an alert, so that a viewer can see how a reading reached its limit.
A viewer opens a chart by hand, and an alert never opens one by itself.
Still to be decided are how it looks and which input opens it. It doesn't necessarily get a page of its own.

- **What to plot:** the entities that the alert's conditions read, which the config already names. Numbers are drawn as traces, and states such as `on` as bands.
- **Limits:** the thresholds in the alert's conditions, including one that follows another value.
- **Events:** when the alert was raised, escalated, cleared and acknowledged, from mfdhome's own history.
- **Time span:** a few presets, from 5 or 10 minutes up to the length of the alert log (14 days by default).
- **Data:** Home Assistant's recorder, read when a chart is opened. mfdhome keeps no copy. The recorder keeps 10 days by default, so a longer span needs long-term statistics, which are hourly and only exist for some entities.
- **Rendering:** the server fetches the data and passes it to render with the states, so that render stays pure and charts work on every display.
- **Stretch goal:** a chart of any reading on a page, not only those behind an alert.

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
