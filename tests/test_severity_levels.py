"""Severity held on the board: an alert raised at a level can escalate (asking for
an acknowledgement again), shows the highest severity reached until
acknowledged, then follows its level down; history and the log record it."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mfdhome.conditions import TRUE
from mfdhome.mfd import EMPTY_BOARD, AlertState, Phase, acknowledge, apply_holds, step
from mfdhome.mfd.alerts import Board, Levels, shown
from mfdhome.mfd.history import AlertEvent, EventKind, board_events
from mfdhome.model import AlertDef, Severity
from mfdhome.render.log import event_text, log_rows
from mfdhome.server.history import HistoryStore
from mfdhome.server.store import board_from_json, board_to_json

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
