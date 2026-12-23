# Roadmap

This page lists what is left before 1.0, and ideas for later.
The [changelog](../addon/CHANGELOG.md) lists what each release added.

## 1.0

1.0 means that friends can install and test mfdhome.
They know the owner, and have experience with Home Assistant and software.

| Step | Status |
|---|---|
| Rewrite the docs and examples | Done, 2026-12-23 |
| Test an install from scratch with the starter config, following [new-house.md](new-house.md) | To do |
| Release 1.0.0 | To do |

### The config format freezes

From 1.0, new releases add keys and keep old configs loading (decided 2026-12-15).
Keeping development moving still comes first, so a later release may break the format when holding a change back would stall it.
Any break gets a note in the changelog and an entry in [upgrading.md](upgrading.md).

## Later

### Planned for 1.x

**Config builder.** A graphical app that writes the same YAML a person would.

**Strip charts for alerts.** A chart of the Home Assistant data behind an alert, so that a viewer can see how a reading reached its limit.
How it looks and how a viewer opens it are still to be decided.
The rest is a starting point:

- **What to plot:** the entities that the alert's conditions read, which the config already names. Numbers are drawn as traces, and states such as `on` as bands.
- **Limits:** the thresholds in the alert's conditions, including one that follows another value.
- **Events:** when the alert was raised, escalated, cleared and acknowledged, from mfdhome's own history.
- **Data:** Home Assistant's recorder, read when a chart is opened. mfdhome keeps no copy. Longer spans can use long-term statistics, for entities that have them.
- **Rendering:** the server fetches the data and passes it to render with the states, so that render stays pure and charts work on every display.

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
