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

None of these is scheduled.

**Config**
- A graphical config builder that writes the same YAML a person would.
- A rate derived from a running total, for counters that are only displayed. A counter that an alert uses gets a Home Assistant helper instead.
- Group layouts that adapt, such as wrapping at a width, in addition to the fixed grid.
- `mirror` for user-defined glyphs.

**Alerts**
- Switching a display to an alert's page. Alerts would need a `page` key again.
- A timeline page, with a row for each system, if the log proves hard to scan.

**Displays**
- Flow animation that moves only the arrows.
- Hardware buttons for the mirror.
- A client for a Raspberry Pi Zero with an e-paper panel.
- Tuning line patterns on the E1003 panel: `hatch_spacing`, dot spacing and `core_inset`.
