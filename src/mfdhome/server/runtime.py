"""The live runtime: state in, alert board and history kept current, keys handled,
displays rendered.

The clock is always passed in, so this is testable without real time; the
server supplies ``datetime.now(UTC)``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import date, datetime, timedelta, tzinfo

from mfdhome.conditions.hold import HoldState, held_states, next_change, step_held
from mfdhome.config.inventory import entity_uses
from mfdhome.config.load import Config
from mfdhome.mfd.alerts import (
    Board,
    Pending,
    acknowledge,
    apply_holds,
    evaluate_alerts,
    frozen_alerts,
    most_urgent,
    step,
)
from mfdhome.mfd.display import Display
from mfdhome.mfd.history import (
    HA_EVENT_TYPE,
    AlertEvent,
    EventKind,
    board_events,
    event_data,
    prune,
    state_events,
)
from mfdhome.mfd.keys import Action, KeyActions, key_actions, slot_index
from mfdhome.model.page import LogElement
from mfdhome.model.state import StateSnapshot
from mfdhome.render.alerts import SEVERITY_STATUS, AlertView
from mfdhome.render.controls import Controls
from mfdhome.render.log import log_rows, page_count
from mfdhome.render.page import PageStates, page_states, render_page
from mfdhome.render.zones import TouchMap, touch_map
from mfdhome.server.history import HistoryStore
from mfdhome.server.store import BoardStore
from mfdhome.sources.averaging import Samples, averaged
from mfdhome.sources.bridging import Bridges, bridge_zeros
from mfdhome.sources.scenario import Ack
from mfdhome.sources.staleness import mark_stale
from mfdhome.themes.target import Target
from mfdhome.themes.theme import Theme

logger = logging.getLogger(__name__)

#: Sends an event to Home Assistant: (event type, data). Must not block.
type Publish = Callable[[str, dict[str, object]], None]

#: How long alert history is kept by default.
HISTORY_DAYS = 14


def _samples(config: Config, previous: Samples | None = None) -> Samples | None:
    """Recent values for the displays that show averages (only the entities in use),
    keeping ``previous``'s for those still in use."""
    windows = [d.average for d in config.displays.values() if d.average is not None]
    if not windows:
        return None
    samples = Samples(max(windows), entity_uses(config))
    if previous is not None:
        samples.take(previous)
    return samples


class Runtime:
    """Holds the current state, the shared alert board, its history, each display's
    page, and recent samples for displays that show averages.

    ``history`` is every event in the last ``keep`` (oldest first), loaded from
    ``history_store`` and appended to it as the board changes. Log times are
    shown in ``tz`` (``None``: the machine's local time). ``publish``, when set,
    receives each alert's change as an ``mfdhome_alert`` event for Home Assistant
    (routing notifications is left to HA).
    """

    def __init__(
        self,
        config: Config,
        store: BoardStore | None = None,
        history_store: HistoryStore | None = None,
        keep: timedelta = timedelta(days=HISTORY_DAYS),
        tz: tzinfo | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.history_store = history_store
        self.keep = keep
        self.tz = tz
        self.board: Board = store.load() if store else {}
        self.history: list[AlertEvent] = history_store.load() if history_store else []
        self._pruned_on: date | None = None
        self.connected: bool | None = None  # unknown until the first update
        self._was_connected = False
        self.pending: Pending = {}  # alerts waiting out their hold time
        self.holds: dict[str, HoldState] = {}  # held conditions (defs 'for')
        self._logged: dict[str, str] = {}  # last states of logged entities
        self.state: StateSnapshot = {}
        self.updated_at: datetime | None = None
        self._bridges: Bridges = {}  # last non-zero readings, for bridge_zero
        self.samples = _samples(config)
        self.selected = {d.id: d.home for d in config.displays.values()}
        self.locked = dict.fromkeys(config.displays, False)
        self.log_page = dict.fromkeys(config.displays, 0)  # 0: newest; reset on page change
        self.version = 0  # counts config reloads
        self.publish: Publish | None = None
        self.caption: str | None = None  # a demo's narration, across the top

    def reload(self, config: Config) -> None:
        """Serve ``config`` from now on, keeping what still applies.

        The board, history, states and connection carry over, as do holds in
        progress and averaging samples for the alerts and entities still in use,
        and each display's page and lock while it still offers that page. Alerts
        no longer defined leave the board at the next update, as after a restart;
        the new stale and averaging policies apply from then on too.
        """
        known = config.alerts.by_id()
        self.pending = {k: v for k, v in self.pending.items() if k in known}
        self.holds = {k: v for k, v in self.holds.items() if k in config.defs.held}
        self.samples = _samples(config, self.samples)
        self.config = config
        self.selected = {
            d.id: page if (page := self.selected.get(d.id)) and d.can_show(page) else d.home
            for d in config.displays.values()
        }
        self.locked = {d: self.locked.get(d, False) for d in config.displays}
        self.log_page = dict.fromkeys(config.displays, 0)
        self.version += 1

    @property
    def displays(self) -> dict[str, Display]:
        """Configured displays by id."""
        return dict(self.config.displays)

    def update(self, raw: StateSnapshot, now: datetime, connected: bool = True) -> bool:
        """Take a new snapshot: bridge zero readings, mark stale entities, step held
        conditions (their values join the snapshot), record samples for averaging,
        step alerts, and save the board if it changed.

        Returns whether the board changed. Call it on every HA change and on a
        periodic tick (entities go stale without any event).

        While Home Assistant is disconnected (``connected`` false) the board is
        frozen: every entity reads as unavailable, and stepping would raise or
        clear alerts across the house for a mere network blip. Losing and
        regaining the connection are recorded in the history instead. The board
        is frozen under a stand-in config too (``config.problem``), which has no
        alerts.
        """
        defs = self.config.defs
        bridged, self._bridges = bridge_zeros(raw, defs.bridge_zero, self._bridges, now)
        fresh = mark_stale(bridged, defs.stale_after, now)
        self.holds = step_held(defs.held, fresh, self.holds, now)
        self.state = {**fresh, **held_states(self.holds)}
        self.updated_at = now
        if self.samples is not None:
            self.samples.record(self.state, now)
        # Lost only once it was up; restored only after a loss (not at startup).
        kind = None
        if self.connected and not connected:
            kind = EventKind.CONNECTION_LOST
        elif self.connected is False and connected and self._was_connected:
            kind = EventKind.CONNECTION_RESTORED
        if kind is not None:
            logger.info("Home Assistant %s", kind.value.replace("_", " "))
            self.record([AlertEvent(now, kind)])
        self.connected = connected
        self._was_connected = self._was_connected or connected
        changed = False
        if connected and self.config.problem is None:
            alerts = self.config.alerts.alerts
            # Alerts behind a link that's down are frozen; their holds start afresh.
            frozen = frozen_alerts(alerts, self.config.alerts.links, self.state, now)
            live = [a for a in alerts if a.id not in frozen]
            raised, self.pending = apply_holds(
                live,
                evaluate_alerts(live, self.state, self.board, now),
                self.board,
                self.pending,
                now,
            )
            changed = self._set_board(step(self.board, alerts, raised, now, frozen), now)
            logged, self._logged = state_events(
                self._logged, self.state, self.config.alerts.logged, now
            )
            self.record(logged)
        else:
            # After reconnecting (or loading the config), conditions must hold afresh.
            # A stand-in config defines no alerts: the board waits for the real one.
            self.pending = {}
        self._prune(now)
        return changed

    def next_change(self) -> datetime | None:
        """When a held condition will next change, if nothing else does: the server
        updates then, so the change shows on time rather than at the next tick."""
        return next_change(self.config.defs.held, self.holds)

    def reset(self) -> None:
        """Forget the board, history, holds, samples and connection: a demo starting
        over. Pages and locks stay; stores, if any, are emptied too."""
        self.board, self.history, self.pending, self.holds = {}, [], {}, {}
        self._logged, self._bridges = {}, {}
        self.samples = _samples(self.config)
        self.connected, self._was_connected = None, False
        self.caption = None
        if self.store is not None:
            self.store.save({})
        if self.history_store is not None:
            self.history_store.replace([])

    def acknowledge(self, by: str, now: datetime, ids: Iterable[str] | None = None) -> bool:
        """Acknowledge ``ids`` (everything if ``None``) on behalf of display ``by``."""
        return self._set_board(acknowledge(self.board, by, now, ids), now, by)

    def acknowledge_step(self, ack: Ack, by: str, now: datetime) -> bool:
        """A scenario step's acknowledgement: the banner's alert, ``all``, or these ids."""
        if ack == "banner":
            return self.acknowledge_banner(by, now)
        return self.acknowledge(by, now, None if ack == "all" else ack)

    def acknowledge_banner(self, by: str, now: datetime) -> bool:
        """Acknowledge the alert the banner names (the most urgent caution/warning)."""
        urgent = most_urgent(self.board, self.config.alerts.alerts)
        return urgent is not None and self.acknowledge(by, now, ids=[urgent.id])

    def select(self, display_id: str, page_id: str) -> bool:
        """Show ``page_id`` on a display, if the display offers it.

        Displays change pages with their keys; this is for one-off renders
        (``mfdhome render --page``).
        """
        display = self.config.displays.get(display_id)
        if display is None or not display.can_show(page_id):
            return False
        self._show(display_id, page_id)
        return True

    def _show(self, display_id: str, page_id: str) -> None:
        if page_id != self.selected[display_id]:
            self.log_page[display_id] = 0  # a log always opens on its newest entries
        self.selected[display_id] = page_id

    def _log(self, page_id: str) -> LogElement | None:
        """The alert log on page ``page_id``, if it has one."""
        page = self.config.pages[page_id]
        return next((e for e in page.elements if isinstance(e, LogElement)), None)

    def _log_page(self, display_id: str, page_id: str) -> int:
        """The log page ``page_id`` shows on a display: its current one, or the
        newest entries on a page it would open."""
        return self.log_page[display_id] if page_id == self.selected[display_id] else 0

    def actions(self, display_id: str, page: str | None = None) -> KeyActions:
        """What each key does on the display's current page (or on ``page``)."""
        display = self.config.displays[display_id]
        page_id = page or self.selected[display_id]
        return key_actions(display, page_id, self._log(page_id) is not None)

    def destinations(self, display_id: str) -> list[str]:
        """The pages the display's keys would open now (PREV, NEXT, ALERTS),
        without the current page or repeats; none while it's locked."""
        display = self.config.displays[display_id]
        current = self.selected[display_id]
        if self.locked[display_id]:
            return []
        targets: list[str] = []
        for action in self.actions(display_id):
            match action:
                case Action.PREV | Action.NEXT:
                    target = display.step(current, -1 if action is Action.PREV else 1)
                case Action.ALERTS:
                    target = display.alerts_page
                case _:
                    continue
            if target != current and target not in targets:
                targets.append(target)
        return targets

    def _turn_log(self, display_id: str, delta: int) -> bool:
        """Move the log ``delta`` pages older (positive) or newer, within its pages."""
        log = self._log(self.selected[display_id])
        if log is None:
            return False
        alerts = self.config.alerts.by_id()
        logged = {e.entity_id: e for e in self.config.alerts.logged}
        pages = page_count(log, len(log_rows(self.history, alerts, log.systems, logged)))
        current = self.log_page[display_id]
        target = min(max(current + delta, 0), pages - 1)
        self.log_page[display_id] = target
        return target != current

    def press(self, display_id: str, key: str, now: datetime) -> Action | None:
        """Press key ``key`` (position ``"1"`` to ``"4"``) on a display.

        PREV/NEXT step through pages, ALERTS jumps to the alerts page, ACK
        acknowledges the alert the banner names, PG UP/PG DN page the alert
        log, LOCK toggles the lock; while locked, only LOCK does anything.
        Returns the action if it changed something.
        """
        display = self.config.displays.get(display_id)
        slot = slot_index(key)
        if display is None or slot is None:
            return None
        action = self.actions(display_id)[slot]
        if self.locked[display_id] and action is not Action.LOCK:
            return None
        current = self.selected[display_id]
        match action:
            case Action.LOCK:
                self.locked[display_id] = not self.locked[display_id]
                return action
            case Action.ACK:
                return action if self.acknowledge_banner(display_id, now) else None
            case Action.PREV | Action.NEXT:
                target = display.step(current, -1 if action is Action.PREV else 1)
            case Action.ALERTS:
                target = display.alerts_page
            case Action.PAGE_UP | Action.PAGE_DOWN:
                turned = self._turn_log(display_id, 1 if action is Action.PAGE_DOWN else -1)
                return action if turned else None
            case _:
                return None
        self._show(display_id, target)
        return action if target != current else None

    def view(self, display_id: str, now: datetime | None = None) -> StateSnapshot:
        """The state a display shows at ``now`` (default: the last update): live, or
        averaged over the display's window."""
        display = self.config.displays[display_id]
        now = now or self.updated_at
        if display.average is None or self.samples is None or now is None:
            return self.state
        policy = self.config.defs.averaging
        return averaged(self.state, self.samples, display.average, now, policy)

    def render(
        self,
        display_id: str,
        as_of: str | None = None,
        now: datetime | None = None,
        page: str | None = None,
        locked: bool | None = None,
        state: StateSnapshot | None = None,
    ) -> str:
        """The SVG a display should show at ``now`` (default: the last update), with an
        optional "as of" stamp. ``page`` renders another of its pages as a key
        would open it, without switching to it; ``locked`` as the LOCK key would
        leave it, and ``state`` from this view instead of the one at ``now``."""
        page_id, seen, theme, target, view, controls = self._inputs(display_id, now, page)
        if controls is not None and locked is not None:
            controls = replace(controls, locked=locked)
        page_def = self.config.pages[page_id]
        style = self.config.defs.style
        return render_page(
            page_def,
            seen if state is None else state,
            theme,
            target,
            view,
            controls,
            as_of,
            self.caption,
            style,
        )

    def touch_map(
        self,
        display_id: str,
        as_of: str | None = None,
        now: datetime | None = None,
        page: str | None = None,
    ) -> TouchMap:
        """Where a touch acknowledges on what :meth:`render` draws with the same
        arguments (for a panel's touchscreen)."""
        page_id, state, _theme, target, view, controls = self._inputs(display_id, now, page)
        page_def = self.config.pages[page_id]
        keys, stamped = controls is not None, as_of is not None
        return touch_map(page_def, state, view, target, keys, stamped, self.config.defs.style)

    def states(self, display_id: str, now: datetime, page: str | None = None) -> PageStates:
        """The states on what :meth:`render` draws with the same arguments."""
        page_id, state, _theme, _target, view, _keys = self._inputs(display_id, now, page)
        return page_states(self.config.pages[page_id], state, view)

    def _inputs(
        self, display_id: str, now: datetime | None, page: str | None
    ) -> tuple[str, StateSnapshot, Theme, Target, AlertView, Controls | None]:
        """What a display's page is rendered from: the page id, the state as the
        display shows it, its theme and target, the alert view and its keys."""
        display = self.config.displays[display_id]
        page_id = page or self.selected[display_id]
        view = AlertView(
            self.config.alerts.alerts,
            self.config.alerts.systems,
            self.board,
            history=self.history,
            logged={e.entity_id: e for e in self.config.alerts.logged},
            log_page=self._log_page(display_id, page_id),
            tz=self.tz,
            now=now or self.updated_at,
        )
        target = Target(display.id, display.width, display.height)
        controls = None
        if display.controls:
            urgent = most_urgent(self.board, self.config.alerts.alerts)
            alert_status = None if urgent is None else SEVERITY_STATUS[view.severity(urgent)]
            actions = self.actions(display_id, page_id)
            controls = Controls(alert_status, self.locked[display_id], actions)
        theme = self.config.theme(display_id)
        return page_id, self.view(display_id, now), theme, target, view, controls

    def signature(
        self, display_id: str, page: str | None = None, locked: bool | None = None
    ) -> tuple[object, ...]:
        """What a display's image depends on besides Home Assistant's states: the config, the
        page, its lock and log page, the alert board and the history (alerts,
        acknowledgements, connection events). Panel images are redrawn as soon as
        it changes.
        ``page``: the signature it will have once a key opens that page;
        ``locked``: once the LOCK key leaves it so."""
        page_id = page or self.selected[display_id]
        return (
            self.version,
            page_id,
            self.locked[display_id] if locked is None else locked,
            self._log_page(display_id, page_id),
            tuple(sorted(self.board.items(), key=lambda item: item[0])),
            len(self.history),
            self.caption,
        )

    def record(self, events: list[AlertEvent]) -> None:
        """Add events to the history (and its file)."""
        if not events:
            return
        self.history.extend(events)
        if self.history_store is not None:
            self.history_store.append(events)

    def _prune(self, now: datetime) -> None:
        """Drop history older than ``keep``, at most once a day."""
        if self._pruned_on == now.date():
            return
        self._pruned_on = now.date()
        kept = prune(self.history, now, self.keep)
        if len(kept) != len(self.history):
            self.history = kept
            if self.history_store is not None:
                self.history_store.replace(kept)

    def _set_board(self, board: Board, now: datetime, by: str | None = None) -> bool:
        if board == self.board:
            return False
        known = self.config.alerts.by_id()
        events = board_events(self.board, board, now, known, by)
        self.record(events)
        if self.publish is not None:
            for event in events:
                if (data := event_data(event, known)) is not None:
                    self.publish(HA_EVENT_TYPE, data)
        self.board = board
        if self.store is not None:
            self.store.save(board)
        return True
