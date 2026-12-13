"""Severity held on the board: an alert raised at a level can escalate (asking for
an acknowledgement again), shows the highest severity reached until
acknowledged, then follows its level down; history and the log record it."""

import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mfdhome.conditions import TRUE
from mfdhome.config import ConfigError, load_config
from mfdhome.config.inventory import entity_uses
from mfdhome.config.load import load_alerts
from mfdhome.mfd import (
    EMPTY_BOARD,
    AlertState,
    Phase,
    acknowledge,
    apply_holds,
    evaluate_alerts,
    step,
)
from mfdhome.mfd.alerts import Board, Levels, shown
from mfdhome.mfd.history import AlertEvent, EventKind, board_events
from mfdhome.model import AlertDef, Page, Severity, Status, snapshot_from_ha_states
from mfdhome.render import render_page
from mfdhome.render.alerts import AlertView
from mfdhome.render.log import event_text, log_rows
from mfdhome.server.history import HistoryStore
from mfdhome.server.runtime import Runtime
from mfdhome.server.store import board_from_json, board_to_json
from mfdhome.themes import LCD, Target
from tests.support import ha_state

T0 = datetime(2026, 1, 1, tzinfo=UTC)
C, W = Severity.CAUTION, Severity.WARNING
SOC = AlertDef("soc", C, "BATT", "BATTERY LOW", TRUE)
HELD = AlertDef("held", C, "BATT", "HELD", TRUE, hold=timedelta(minutes=5))


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


class House:
    def __init__(self, alert: AlertDef = SOC) -> None:
        self.alert = alert
        self.board: Board = EMPTY_BOARD
        self.pending: dict[str, datetime] = {}
        self.events: list[AlertEvent] = []

    def step(self, minute: float, level: Severity | None) -> AlertState:
        levels: Levels = {} if level is None else {self.alert.id: level}
        effective, self.pending = apply_holds(
            [self.alert], levels, self.board, self.pending, at(minute)
        )
        return self.apply(step(self.board, [self.alert], effective, at(minute)), minute)

    def ack(self, minute: float) -> AlertState:
        return self.apply(acknowledge(self.board, "workshop", at(minute)), minute, "workshop")

    def apply(self, board: Board, minute: float, by: str | None = None) -> AlertState:
        known = {self.alert.id: self.alert}
        self.events += board_events(self.board, board, at(minute), known, by)
        self.board = board
        return self.state

    @property
    def state(self) -> AlertState:
        return self.board.get(self.alert.id, AlertState())

    def shown(self) -> tuple[Phase, Severity]:
        return self.state.phase, shown(self.alert, self.state)

    def kinds(self) -> list[tuple[str, Severity | None]]:
        return [(e.kind.value, e.severity) for e in self.events]


def test_escalating_asks_for_an_acknowledgement_again() -> None:
    house = House()
    house.step(0, C)
    house.ack(1)
    assert house.shown() == (Phase.ACTIVE_ACKED, C)
    assert house.step(2, W).phase is Phase.ACTIVE_UNACKED
    assert house.shown() == (Phase.ACTIVE_UNACKED, W) and house.state.since == T0  # same raise
    assert house.kinds() == [("raised", None), ("acked", None), ("escalated", W)]


def test_the_peak_shows_until_acknowledged_then_follows_the_level_down() -> None:
    house = House()
    house.step(0, W)  # raised straight at warning
    house.step(1, C)
    assert house.shown() == (Phase.ACTIVE_UNACKED, W)  # still the peak
    house.ack(2)
    assert house.shown() == (Phase.ACTIVE_ACKED, W)
    house.step(3, C)
    assert house.shown() == (Phase.ACTIVE_ACKED, C)  # followed down, silently
    assert house.kinds() == [("raised", W), ("acked", W)]


def test_a_latched_alert_keeps_its_peak() -> None:
    house = House()
    house.step(0, W)
    house.step(1, None)
    assert house.shown() == (Phase.CLEARED_UNACKED, W)
    house.step(2, C)  # raised again, lower
    assert house.shown() == (Phase.ACTIVE_UNACKED, W)
    assert house.kinds() == [("raised", W), ("cleared", W), ("raised", W)]


def test_an_unacknowledged_alert_escalates_in_place() -> None:
    house = House()
    house.step(0, C)
    house.step(1, W)
    assert house.shown() == (Phase.ACTIVE_UNACKED, W)
    assert house.kinds() == [("raised", None), ("escalated", W)]


def test_a_hold_delays_escalating_and_following_down() -> None:
    house = House(HELD)
    house.step(0, C)
    house.step(5, C)
    house.ack(6)
    house.step(7, W)
    house.step(9, C)  # a blip: the wait restarts
    house.step(10, W)
    assert house.shown() == (Phase.ACTIVE_ACKED, C)
    house.step(15, W)
    assert house.shown() == (Phase.ACTIVE_UNACKED, W)
    house.ack(16)
    house.step(17, C)
    assert house.shown() == (Phase.ACTIVE_ACKED, W)  # following down waits too
    house.step(22, C)
    assert house.shown() == (Phase.ACTIVE_ACKED, C)


def test_boards_and_history_keep_the_severity(tmp_path: Path) -> None:
    board = {
        "soc": AlertState(Phase.ACTIVE_UNACKED, T0, severity=W),
        "x": AlertState(Phase.ACTIVE_ACKED, T0),
    }
    assert board_from_json(board_to_json(board)) == board
    assert "severity" not in board_to_json(board)["x"]  # only differences are stored
    store = HistoryStore(tmp_path / "history.jsonl")
    events = [
        AlertEvent(T0, EventKind.ESCALATED, "soc", severity=W),
        AlertEvent(T0, EventKind.RAISED, "soc"),
    ]
    store.append(events)
    assert store.load() == events


def test_log_rows_show_the_severity_at_the_time() -> None:
    events = [
        AlertEvent(at(0), EventKind.RAISED, "soc"),
        AlertEvent(at(1), EventKind.ESCALATED, "soc", severity=W),
    ]
    escalated, raised = log_rows(events, {"soc": SOC})
    assert (raised.shown, escalated.shown) == (C, W)
    assert event_text(escalated) == "ESCALATED"


# --- levels in alerts.yaml ---------------------------------------------------------

LEVELS = """\
systems: {BATT: {label: BATT}, WATER: {label: WATER}}
alerts:
  - id: battery
    system: BATT
    message: BATTERY LOW
    short: LOW
    levels:
      - {severity: caution, when: [{entity: sensor.soc, le: 25}]}
      - {severity: warning, message: BATTERY CRITICAL, short: CRIT,
         when: [{entity: sensor.soc, le: 10}]}
  - id: tank
    system: WATER
    message: TANK LOW
    short: TANK
    each:
      - {entity: sensor.tank_a, short: A}
    levels:
      - {severity: caution, when: [{lt: 30}]}
      - {severity: warning, short: DRY, message: TANK DRY, when: [{lt: 5}]}
"""


def load_levels(tmp_path: Path, body: str = LEVELS) -> dict[str, AlertDef]:
    path = tmp_path / "alerts.yaml"
    path.write_text(textwrap.dedent(body))
    return load_alerts(path).by_id()


def soc(value: str, entity: str = "sensor.soc") -> dict:
    return snapshot_from_ha_states([ha_state(entity, value)])


def test_the_highest_holding_level_wins(tmp_path: Path) -> None:
    alerts = load_levels(tmp_path)
    battery = alerts["battery"]
    assert battery.severity is C  # its lowest level
    assert evaluate_alerts([battery], soc("40")) == {}
    assert evaluate_alerts([battery], soc("20")) == {"battery": C}
    assert evaluate_alerts([battery], soc("8")) == {"battery": W}
    assert (battery.label_at(C), battery.message_at(C)) == ("LOW", "BATTERY LOW")
    assert (battery.label_at(W), battery.message_at(W)) == ("CRIT", "BATTERY CRITICAL")


def test_instances_take_levels(tmp_path: Path) -> None:
    tank = load_levels(tmp_path)["tank.a"]
    assert evaluate_alerts([tank], soc("3", "sensor.tank_a")) == {"tank.a": W}
    assert (tank.label_at(C), tank.label_at(W)) == ("TANK A", "DRY A")
    assert tank.message_at(W) == "TANK DRY: A"


def test_a_tile_and_banner_read_the_severity_shown(tmp_path: Path) -> None:
    battery = load_levels(tmp_path)["battery"]
    board = {"battery": AlertState(Phase.ACTIVE_UNACKED, T0, severity=W)}
    view = AlertView((battery,), {}, board)
    [tile] = view.tiles("BATT", soc("8"))
    assert tile.label == "CRIT" and tile.look.status is Status.WARNING
    svg = render_page(Page("p", "P", 400, 300), {}, LCD, Target("t", 400, 300), view)
    assert ">BATTERY CRITICAL<" in svg


def test_level_errors(tmp_path: Path) -> None:
    body = """\
    systems: {B: {label: B}}
    alerts:
      - {id: a, system: B, message: A, severity: caution,
         levels: [{severity: warning, when: [{entity: sensor.x, lt: 1}]}]}
      - {id: b, system: B, message: B, levels: [
          {severity: warning, when: [{entity: sensor.x, lt: 1}]},
          {severity: warning, when: [{entity: sensor.x, lt: 2}]}]}
      - {id: c, system: B, message: C, levels: [{severity: notice, when: []}]}
      - {id: d, system: B, message: D, levels: [
          {severity: warning, short: THIRTEEN CHARS, when: [{entity: sensor.x, lt: 1}]}]}
      - {id: e, system: B, message: E}
    """
    with pytest.raises(ConfigError) as info:
        load_levels(tmp_path, body)
    msgs = [f"{i.loc}: {i.message}" for i in info.value.issues]
    assert any("'levels' replaces 'severity'" in m for m in msgs)
    assert any("each severity at most one level" in m for m in msgs)
    assert any(m.startswith("alerts[2].levels[0].severity: Input should be") for m in msgs)
    assert any(m.startswith("alerts[3].levels[0].short: tile label 'THIRTEEN CHARS'") for m in msgs)
    assert any("give 'severity' (or 'levels')" in m for m in msgs)


def test_a_caution_escalates_after_its_time(tmp_path: Path) -> None:
    body = """\
    systems: {F: {label: F}}
    alerts:
      - {id: warm, severity: caution, system: F, message: FREEZER WARM, short: WARM,
         escalate: 30m, when: [{entity: sensor.freezer, gt: 10}]}
    """
    warm = load_levels(tmp_path, body)["warm"]
    hot = soc("15", "sensor.freezer")
    board: Board = {"warm": AlertState(Phase.ACTIVE_ACKED, T0)}
    assert evaluate_alerts([warm], hot, board, at(29)) == {"warm": C}
    assert evaluate_alerts([warm], hot, board, at(30)) == {"warm": W}  # asks for an ACK again
    assert evaluate_alerts([warm], soc("5", "sensor.freezer"), board, at(30)) == {}
    later = step(board, [warm], evaluate_alerts([warm], hot, board, at(30)), at(30))
    assert later["warm"] == AlertState(Phase.ACTIVE_UNACKED, T0, severity=W)


def test_a_warning_never_escalates(tmp_path: Path) -> None:
    body = """\
    systems: {F: {label: F}}
    alerts:
      - {id: a, severity: warning, system: F, message: A, escalate: 5m, when: []}
      - {id: b, severity: advisory, system: F, message: B, escalate: 5m, when: []}
      - {id: c, system: F, message: C, escalate: 5m,
         levels: [{severity: warning, when: []}]}
    """
    with pytest.raises(ConfigError) as info:
        load_levels(tmp_path, body)
    msgs = [f"{i.loc}: {i.message}" for i in info.value.issues]
    error = "a warning can't escalate (only an advisory or a caution)"
    assert msgs == [f"alerts[0].escalate: {error}", f"alerts[2].escalate: {error}"]


# --- advisories that escalate ----------------------------------------------------

A = Severity.ADVISORY
RADON = AlertDef("radon", A, "AQI", "RADON ELEVATED", TRUE)
DOOR = AlertDef("door", A, "SEC", "DOOR OPEN", TRUE, escalate=timedelta(hours=2))


def test_an_advisory_level_rises_to_a_caution_that_asks_for_an_ack() -> None:
    house = House(RADON)
    house.step(0, A)
    assert house.shown() == (Phase.ACTIVE_UNACKED, A)  # no attention: an advisory
    house.step(1, C)
    assert house.shown() == (Phase.ACTIVE_UNACKED, C) and house.state.since == T0
    house.ack(2)
    house.step(3, A)
    assert house.shown() == (Phase.ACTIVE_ACKED, A)  # followed down, silently
    house.step(4, C)
    assert house.shown() == (Phase.ACTIVE_UNACKED, C)  # rising again asks again
    house.ack(5)
    house.step(6, A)
    house.step(7, None)
    assert house.kinds() == [
        ("raised", None),
        ("escalated", C),
        ("acked", C),
        ("escalated", C),
        ("acked", C),
        ("cleared", None),  # back at advisory: the log reads END
    ]
    texts = [event_text(r) for r in reversed(log_rows(house.events, {"radon": RADON}))]
    assert texts == ["START", "ESCALATED", "ACK WORKSHOP", "ESCALATED", "ACK WORKSHOP", "END"]


def test_an_escalated_advisory_latches_at_its_peak() -> None:
    house = House(RADON)
    house.step(0, A)
    house.step(1, C)
    house.step(2, None)
    assert house.shown() == (Phase.CLEARED_UNACKED, C)
    texts = [event_text(r) for r in reversed(log_rows(house.events, {"radon": RADON}))]
    assert texts == ["START", "ESCALATED", "CLEARED"]


def test_an_advisory_that_never_rises_behaves_as_before() -> None:
    house = House(RADON)
    house.step(0, A)
    house.step(1, None)
    assert house.shown() == (Phase.INACTIVE, A)
    assert house.kinds() == [("raised", None), ("cleared", None)]


def test_an_advisory_escalates_one_step_after_its_time() -> None:
    board: Board = {"door": AlertState(Phase.ACTIVE_UNACKED, T0)}
    assert evaluate_alerts([DOOR], {}, board, at(119)) == {"door": A}
    assert evaluate_alerts([DOOR], {}, board, at(120)) == {"door": C}  # not a warning
    assert evaluate_alerts([DOOR], {}, board, at(600)) == {"door": C}
    later = step(board, [DOOR], evaluate_alerts([DOOR], {}, board, at(120)), at(120))
    assert later["door"] == AlertState(Phase.ACTIVE_UNACKED, T0, severity=C)


def test_advisory_levels_load(tmp_path: Path) -> None:
    body = """\
    systems: {AQI: {label: AQI}}
    alerts:
      - id: radon
        system: AQI
        message: RADON ELEVATED
        short: RADON
        levels:
          - {severity: advisory, when: [{entity: sensor.radon, gt: 2.7}]}
          - {severity: caution, message: RADON HIGH, short: RADON HI,
             when: [{entity: sensor.radon, ge: 4}]}
    """
    radon = load_levels(tmp_path, body)["radon"]
    assert radon.severity is A
    assert evaluate_alerts([radon], soc("3", "sensor.radon")) == {"radon": A}
    assert evaluate_alerts([radon], soc("4", "sensor.radon")) == {"radon": C}
    assert radon.label_at(C) == "RADON HI" and radon.message_at(C) == "RADON HIGH"


def test_clear_keeps_an_alert_raised_until_it_holds(tmp_path: Path) -> None:
    body = """\
    systems: {W: {label: W}}
    alerts:
      - {id: hot, severity: caution, system: W, message: HOT, for: 0,
         when: [{entity: sensor.t, gt: 80}], clear: [{entity: sensor.t, lt: 75}]}
      - id: tank
        severity: caution
        system: W
        message: TANK
        each: [{entity: sensor.tank_a, short: A}]
        when: [{gt: 80}]
        clear: [{lt: 75}]
    """
    alerts = load_levels(tmp_path, body)
    hot, tank = alerts["hot"], alerts["tank.a"]
    raised: Board = {"hot": AlertState(Phase.ACTIVE_ACKED, T0)}
    assert evaluate_alerts([hot], soc("78", "sensor.t")) == {}  # not raised yet: needs 80
    assert evaluate_alerts([hot], soc("78", "sensor.t"), raised) == {"hot": C}  # stays
    assert evaluate_alerts([hot], soc("74", "sensor.t"), raised) == {}  # clears
    tank_raised: Board = {"tank.a": AlertState(Phase.ACTIVE_ACKED, T0)}
    assert evaluate_alerts([tank], soc("78", "sensor.tank_a"), tank_raised) == {"tank.a": C}


# --- links ----------------------------------------------------------------------

LINKS = """\
systems: {NET: {label: NET}}
links:
  unifi: {when: [{entity: sensor.gateway, eq: connected}]}
alerts:
  - {id: ap, severity: caution, system: NET, message: AP OFFLINE, short: AP, for: 5m,
     requires: [unifi], when: [{entity: sensor.ap, eq: disconnected}]}
"""


def runtime(tmp_path: Path, body: str = LINKS) -> Runtime:
    (tmp_path / "alerts.yaml").write_text(textwrap.dedent(body))
    return Runtime(load_config(tmp_path))


def net(gateway: str, ap: str) -> dict:
    return snapshot_from_ha_states([ha_state("sensor.gateway", gateway), ha_state("sensor.ap", ap)])


def test_a_link_down_freezes_its_alerts(tmp_path: Path) -> None:
    rt = runtime(tmp_path)
    rt.update(net("connected", "disconnected"), at(0))
    rt.update(net("disconnected", "disconnected"), at(3))  # the controller goes: frozen
    rt.update(net("disconnected", "disconnected"), at(10))
    assert rt.board == {}  # the hold didn't run out while frozen
    rt.update(net("connected", "disconnected"), at(11))  # back: the hold starts afresh
    rt.update(net("connected", "disconnected"), at(15))
    assert rt.board == {}
    rt.update(net("connected", "disconnected"), at(16))
    assert rt.board["ap"].phase is Phase.ACTIVE_UNACKED
    rt.update(net("unavailable", "unavailable"), at(30))  # frozen as it is: no clear
    assert rt.board["ap"].phase is Phase.ACTIVE_UNACKED
    assert [e.kind for e in rt.history] == [EventKind.RAISED]
    assert entity_uses(rt.config)["sensor.gateway"] == ["alerts:links.unifi"]


def test_requires_names_a_link(tmp_path: Path) -> None:
    body = LINKS.replace("requires: [unifi]", "requires: [zwave]")
    with pytest.raises(ConfigError, match=r"requires\[0\]: unknown link 'zwave'; expected: unifi"):
        runtime(tmp_path, body)


# --- combinations ---------------------------------------------------------------


def errors_for(tmp_path: Path, extra: str) -> list[str]:
    body = f"""\
    systems: {{B: {{label: B}}}}
    alerts:
      - {{id: a, severity: caution, system: B, message: A, {extra},
         when: [{{entity: sensor.x, gt: 1}}]}}
    """
    with pytest.raises(ConfigError) as info:
        load_levels(tmp_path, body)
    return [f"{i.loc}: {i.message}" for i in info.value.issues]


@pytest.mark.parametrize("extra", ["for: -60", "escalate: -60"])
def test_durations_are_never_negative(tmp_path: Path, extra: str) -> None:
    [msg] = errors_for(tmp_path, extra)
    assert msg.endswith("must not be negative")


def test_escalate_zero_is_an_error_not_never(tmp_path: Path) -> None:
    [msg] = errors_for(tmp_path, "escalate: 0")
    assert "'escalate' must be longer than 0" in msg


HYSTERESIS = """\
systems: {BATT: {label: BATT}}
alerts:
  - id: battery
    system: BATT
    message: BATTERY LOW
    short: LOW
    escalate: 1h
    clear: [{entity: sensor.soc, gt: 35}]
    levels:
      - {severity: caution, when: [{entity: sensor.soc, le: 25}]}
      - {severity: warning, when: [{entity: sensor.soc, le: 10}]}
"""


def test_held_by_clear_an_alert_sits_at_its_lowest_level(tmp_path: Path) -> None:
    battery = load_levels(tmp_path, HYSTERESIS)["battery"]
    acked = {"battery": AlertState(Phase.ACTIVE_ACKED, T0, severity=W)}
    # Recovering past the caution limit, not yet clear: caution, as at SOC 20.
    assert evaluate_alerts([battery], soc("30"), acked, at(1)) == {"battery": C}
    assert evaluate_alerts([battery], soc("20"), acked, at(1)) == {"battery": C}
    assert evaluate_alerts([battery], soc("40"), acked, at(1)) == {}
    # Unacknowledged, it still shows the peak (the step keeps it).
    unacked = {"battery": AlertState(Phase.ACTIVE_UNACKED, T0, severity=W)}
    after = step(unacked, [battery], evaluate_alerts([battery], soc("30"), unacked, at(1)), at(1))
    assert after["battery"].severity is W


def test_a_caution_level_escalates_with_time_too(tmp_path: Path) -> None:
    battery = load_levels(tmp_path, HYSTERESIS)["battery"]
    board = {"battery": AlertState(Phase.ACTIVE_ACKED, T0)}
    assert evaluate_alerts([battery], soc("20"), board, at(60)) == {"battery": W}


def test_the_condition_wins_over_clear(tmp_path: Path) -> None:
    body = HYSTERESIS.replace("gt: 35", "gt: 0")  # 'clear' holds the whole time
    battery = load_levels(tmp_path, body)["battery"]
    board = {"battery": AlertState(Phase.ACTIVE_ACKED, T0)}
    assert evaluate_alerts([battery], soc("20"), board, at(1)) == {"battery": C}
    assert evaluate_alerts([battery], soc("30"), board, at(1)) == {}
