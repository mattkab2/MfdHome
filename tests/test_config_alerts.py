"""Tests for alerts.yaml loading."""

import textwrap
from pathlib import Path

import pytest

from mfdhome.conditions import EvalContext, holds
from mfdhome.config import Alerts, ConfigError, Defs, load_alerts, load_config, load_defs
from mfdhome.model import Severity, System, snapshot_from_ha_states
from tests.support import ha_state

ALERTS = """\
systems:
  GRID: {label: GRID}
  BATT: {label: BATTERY}
alerts:
  - id: grid_lost
    severity: warning
    system: GRID
    message: GRID POWER LOST
    short: LOST
    when: [grid_lost]
  - id: battery_low
    severity: caution
    system: BATT
    message: BATTERY LOW
    short: LOW
    any:
      - {entity: sensor.battery_soc, le: 25}
      - {entity: sensor.battery, attribute: soc, le: 25}
  - id: exporting
    severity: advisory
    system: GRID
    message: EXPORTING
    short: EXPORT
    when: [{entity: sensor.grid_power, lt: -1000}]
"""
DEFS = "conditions:\n  grid_lost: {when: [{entity: sensor.grid_power, unavailable: true}]}\n"


def write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body))
    return path


def errors(path: Path, defs: Defs | None = None) -> list[str]:
    with pytest.raises(ConfigError) as info:
        load_alerts(path, defs)
    return [f"{i.line}: {i.loc}: {i.message}" for i in info.value.issues]


def test_load_alerts(tmp_path: Path) -> None:
    defs = load_defs(write(tmp_path / "defs.yaml", DEFS))
    alerts = load_alerts(write(tmp_path / "alerts.yaml", ALERTS), defs)
    assert alerts.systems == {"GRID": System("GRID", "GRID"), "BATT": System("BATT", "BATTERY")}
    assert [(a.id, a.severity, a.system) for a in alerts.alerts] == [
        ("grid_lost", Severity.WARNING, "GRID"),
        ("battery_low", Severity.CAUTION, "BATT"),
        ("exporting", Severity.ADVISORY, "GRID"),
    ]
    grid_lost = alerts.by_id()["grid_lost"]
    assert holds(grid_lost.condition, EvalContext(snapshot_from_ha_states([])))
    live = snapshot_from_ha_states([ha_state("sensor.grid_power", "100")])
    assert not holds(grid_lost.condition, EvalContext(live))


def test_severity_properties() -> None:
    assert [s.rank for s in Severity] == [0, 1, 2]
    assert not Severity.ADVISORY.needs_ack
    assert Severity.CAUTION.needs_ack and Severity.WARNING.needs_ack


def test_alert_errors(tmp_path: Path) -> None:
    path = write(
        tmp_path / "alerts.yaml",
        """\
        systems: {GRID: {label: GRID}}
        alerts:
          - {id: a, severity: warning, system: GRID, message: A,
             when: [{channel: state, eq: off}]}
          - {id: a, severity: caution, system: HVAC, message: B,
             when: [missing]}
          - {id: c, severity: caution, system: GRID, message: C,
             when: [{entity: sensor.x, eq: 1}]}
          - {id: d, severity: severe, system: GRID, message: D, when: []}
          - {id: e, severity: caution, system: GRID, message: GRID POWER LOST, when: []}
          - {id: f, severity: caution, system: GRID, message: E, short: THIRTEEN CHARS,
             when: []}
        """,
    )
    msgs = errors(path)
    too_long = (
        "doesn't fit a tile (at most 7 characters a line, two lines split at a space):"
        " give a shorter 'short'"
    )
    assert f"10: alerts[4].message: tile label 'GRID POWER LOST' {too_long}" in msgs
    assert f"11: alerts[5].short: tile label 'THIRTEEN CHARS' {too_long}" in msgs
    assert "4: alerts[0].when[0].channel: alerts have no channels; use 'entity'" in msgs
    assert "5: alerts[1].id: duplicate alert id 'a'" in msgs
    assert "5: alerts[1].system: unknown system 'HVAC'; expected: GRID" in msgs
    assert "6: alerts[1].when[0]: unknown condition 'missing'" in msgs
    assert any(m.startswith("9: alerts[3].severity: unknown value") for m in msgs)


def test_named_condition_with_channel_rejected_in_alerts(tmp_path: Path) -> None:
    defs = load_defs(
        write(tmp_path / "defs.yaml", "conditions:\n  off: {when: [{channel: state, eq: off}]}\n")
    )
    path = write(
        tmp_path / "alerts.yaml",
        """\
        systems: {GRID: {label: GRID}}
        alerts:
          - {id: a, severity: advisory, system: GRID, message: A, when: [off]}
        """,
    )
    [msg] = errors(path, defs=defs)
    assert msg == (
        "3: alerts[0].when[0]: condition 'off' uses channel 'state'; alerts can only use 'entity'"
    )


def test_config_without_alerts_file(tmp_path: Path) -> None:
    write(tmp_path / "pages/p.yaml", "title: P\ncanvas: {width: 1, height: 1}\n")
    assert load_config(tmp_path).alerts.alerts == ()


def page_with(tmp_path: Path, elements: str) -> Path:
    body = "title: P\ncanvas: {width: 1000, height: 600}\nelements:\n"
    return write(tmp_path / "p.yaml", body + textwrap.indent(textwrap.dedent(elements), "  "))


def loaded_alerts(tmp_path: Path) -> tuple[Defs, Alerts]:
    defs = load_defs(write(tmp_path / "defs.yaml", DEFS))
    return defs, load_alerts(write(tmp_path / "alerts.yaml", ALERTS), defs)


def test_tiles_grid_and_alert_status(tmp_path: Path) -> None:
    from mfdhome.config import load_page
    from mfdhome.model import Frame, GroupElement, LineElement, StatusSpec, TileElement

    defs, alerts = loaded_alerts(tmp_path)
    path = page_with(
        tmp_path,
        """\
        - {id: ann, type: group, at: [20, 30], frame: none, padding: 0, grid: {columns: 1, gap: 10},
           item_defaults: {type: tile}, items: [{system: GRID}, {system: BATT}]}
        - {id: solo, type: tile, at: [500, 300], system: BATT, label: BATT SYS}
        - id: feed
          type: line
          from: [0, 0]
          to: [1, 0]
          status: {systems: [GRID], alerts: [battery_low]}
        """,
    )
    page = load_page(path, defs, alerts)
    grid, solo, feed = page.elements
    assert isinstance(grid, GroupElement)  # a frameless, unpadded group of tiles
    assert grid.frame is Frame.NONE and grid.size == (108, 106)
    assert grid.items == (
        TileElement("ann.GRID", (74, 54), "GRID"),
        TileElement("ann.BATT", (74, 112), "BATT"),
    )
    assert solo == TileElement("solo", (500, 300), "BATT", "BATT SYS")
    assert isinstance(feed, LineElement)
    assert feed.status == StatusSpec((), ("GRID",), ("battery_low",))


def test_tile_reference_errors(tmp_path: Path) -> None:
    from mfdhome.config import load_page

    defs, alerts = loaded_alerts(tmp_path)
    path = page_with(
        tmp_path,
        """\
        - {id: ann, type: tile_grid, at: [0, 0], columns: 1, tiles: [GRID]}
        - {id: ann2, type: group, at: [0, 0], grid: {columns: 2},
           items: [{type: tile, system: HVAC}]}
        - {id: t, type: tile, at: [0, 0], system: WX, label: OVERLONG}
        - id: l
          type: line
          from: [0, 0]
          to: [1, 0]
          status: {systems: [NET], alerts: [nope]}
        """,
    )
    with pytest.raises(ConfigError) as info:
        load_page(path, defs, alerts)
    msgs = [f"{i.line}: {i.loc}: {i.message}" for i in info.value.issues]
    assert any(
        m.startswith("4: elements[0].type: 'tile_grid' is removed: use a group") for m in msgs
    )
    assert "6: elements[1].items[0].system: unknown system 'HVAC'; expected: GRID, BATT" in msgs
    assert "7: elements[2].system: unknown system 'WX'; expected: GRID, BATT" in msgs
    assert (
        "7: elements[2].label: tile label 'OVERLONG' doesn't fit a tile"
        " (at most 7 characters a line, two lines split at a space)"
    ) in msgs
    assert "12: elements[3].status.systems[0]: unknown system 'NET'; expected: GRID, BATT" in msgs
    assert (
        "12: elements[3].status.alerts[0]: unknown alert 'nope'; "
        "expected: battery_low, exporting, grid_lost" in msgs
    )


def test_tiles_without_alerts_file_explain_why(tmp_path: Path) -> None:
    from mfdhome.config import load_page

    path = page_with(tmp_path, "- {id: t, type: tile, at: [0, 0], system: GRID}\n")
    with pytest.raises(ConfigError, match=r"none defined in alerts\.yaml"):
        load_page(path)
