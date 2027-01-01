"""The live runtime: state in, alert board and history kept current, keys handled,
displays rendered.

The clock is always passed in, so this is testable without real time; the
server supplies ``datetime.now(UTC)``.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, tzinfo

from mfdhome.conditions.hold import HoldState, held_states, next_change, step_held
from mfdhome.config.inventory import entity_uses
from mfdhome.config.load import Config
from mfdhome.mfd.alerts import (
    INACTIVE,
    Board,
    Pending,
    Phase,
    acknowledge,
    apply_holds,
    attention_order,
    evaluate_alerts,
    frozen_alerts,
    most_urgent,
    shown,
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
from mfdhome.mfd.keys import CHART_ACTIONS, Action, KeyActions, key_actions, slot_index
from mfdhome.mfd.strips import strips
from mfdhome.model.alert import Severity
from mfdhome.model.page import LogElement
from mfdhome.model.recording import Recording
from mfdhome.model.state import StateSnapshot
from mfdhome.render.alerts import SEVERITY_STATUS, AlertView
from mfdhome.render.chart import (
    Chart,
    ChartDrawing,
    chart_document,
    chart_note,
    chart_window,
    draw_chart,
)
from mfdhome.render.controls import Controls
from mfdhome.render.log import log_rows, page_count
from mfdhome.render.page import (
    PageStates,
    bottom_strip,
    canvas_height,
    page_states,
    render_page,
)
from mfdhome.render.zones import TouchMap, strip_zones, touch_map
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


#: The last page of a chart, however many it has.
LAST_PAGE = sys.maxsize
#: What the SPAN key steps through, and where it starts.
SPANS = (timedelta(hours=1), timedelta(hours=6), timedelta(hours=24))


@dataclass(frozen=True)
class ChartData:
    """An open chart's readings from ``start`` to ``end``, loaded at ``taken``, when its
    alert had ``events`` events."""

    recording: Recording
    waits: tuple[tuple[datetime, datetime], ...]
    start: datetime
    end: datetime
    taken: datetime
    events: int


@dataclass(frozen=True)
class OpenChart:
    """The strip chart a display shows over its page: of one of ``alerts`` (ids, in
    the order PG DN goes through them), around ``at`` (``None``: wherever the alert
    is best seen, see ``chart_window``). ``page`` may be past the last one, which
    shows the last. ``data`` is ``None`` while it loads, or once that has ``failed``."""

    alerts: tuple[str, ...]
    at: datetime | None
    index: int = 0
    span: timedelta = SPANS[1]
    page: int = 0
    data: ChartData | None = None
    failed: bool = False

    @property
    def alert_id(self) -> str:
        """The alert whose chart shows."""
        return self.alerts[self.index]

    @property
    def wants(self) -> tuple[str, datetime | None, timedelta]:
        """What its data depends on."""
        return self.alert_id, self.at, self.span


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
        self.charts: dict[str, OpenChart] = {}  # by display; loaded by server.charts
        self._drawn: dict[str, tuple[object, ChartDrawing]] = {}  # each chart's last drawing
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
        self.charts = {}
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
        self._logged, self._bridges, self.charts = {}, {}, {}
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
        """What each key does on the display's open chart or current page (or on
        ``page``)."""
        if page is None and display_id in self.charts:
            return CHART_ACTIONS
        display = self.config.displays[display_id]
        page_id = page or self.selected[display_id]
        return key_actions(display, page_id, self._log(page_id) is not None)

    def destinations(self, display_id: str) -> list[str]:
        """The pages the display's keys would open now (PREV, NEXT, ALERTS),
        without the current page or repeats; none while it's locked. With a chart
        open, the page under it."""
        display = self.config.displays[display_id]
        current = self.selected[display_id]
        if self.locked[display_id]:
            return []
        if display_id in self.charts:
            return [current]  # BACK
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
        log, LOCK toggles the lock; while locked, only LOCK does anything. An open
        chart has keys of its own (:meth:`_press_chart`).
        Returns the action if it changed something.
        """
        display = self.config.displays.get(display_id)
        slot = slot_index(key)
        if display is None or slot is None:
            return None
        action = self.actions(display_id)[slot]
        if display_id in self.charts:
            return self._press_chart(display_id, action)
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

    def _press_chart(self, display_id: str, action: Action) -> Action | None:
        """BACK closes the chart, SPAN shows the next longer time (then the shortest),
        PG UP/PG DN turn to its other strips, and past those to the previous or next
        alert's chart, around from the last to the first."""
        chart = self.charts[display_id]
        match action:
            case Action.BACK:
                del self.charts[display_id]
            case Action.SPAN:
                span = SPANS[(SPANS.index(chart.span) + 1) % len(SPANS)]
                # The page stays: its strips may take a page less with other data.
                self.charts[display_id] = replace(chart, span=span, data=None, failed=False)
            case Action.PAGE_UP | Action.PAGE_DOWN:
                pages = self.draw_chart(display_id).pages
                step = 1 if action is Action.PAGE_DOWN else -1
                page = min(chart.page, pages - 1) + step
                if 0 <= page < pages:
                    self.charts[display_id] = replace(chart, page=page)
                elif len(chart.alerts) > 1:
                    index = (chart.index + step) % len(chart.alerts)
                    page = 0 if step > 0 else LAST_PAGE
                    self.charts[display_id] = replace(
                        chart, index=index, page=page, data=None, failed=False
                    )
                else:
                    return None
        return action

    def open_chart(
        self, display_id: str, alert_ids: Iterable[str], at: datetime | None = None
    ) -> bool:
        """Open the strip charts of a tile's alerts on a display: first those lit now, most
        urgent first, then the others, last raised first. The tile of one instance of
        an alert opens its chart, followed by the other instances'. ``at`` centers the
        chart of a single alert on a past event."""
        known = self.config.alerts.by_id()
        alerts = [known[i] for i in alert_ids if i in known]
        if not alerts or self.locked.get(display_id, True):
            return False
        first: tuple[str, ...] = ()
        if len(alerts) == 1 and at is None:
            first = (alerts[0].id,)
            shared = alerts[0].shared.id
            alerts = [a for a in known.values() if a.shared.id == shared]
        lit = attention_order(self.board, alerts) + attention_order(self.board, alerts, True)
        raised = [e.alert_id for e in reversed(self.history) if e.kind is EventKind.RAISED]
        ids = {a.id: None for a in alerts}
        order = dict.fromkeys(
            (*first, *(a.id for a in lit), *(i for i in raised if i in ids), *ids)
        )
        self.charts[display_id] = OpenChart(tuple(order), at)
        return True

    def chart_loaded(
        self, display_id: str, wants: tuple[str, datetime | None, timedelta], data: ChartData | None
    ) -> None:
        """Take what was loaded for a display's chart (``None``: that failed), unless the
        chart has changed since. A failure doesn't replace older data."""
        chart = self.charts.get(display_id)
        if chart is not None and chart.wants == wants:
            data = data or chart.data
            self.charts[display_id] = replace(chart, data=data, failed=data is None)

    def events_of(self, alert_id: str) -> tuple[AlertEvent, ...]:
        """The alert's events in the history, oldest first."""
        return tuple(e for e in self.history if e.alert_id == alert_id)

    def _severity_before(self, alert_id: str) -> Severity | None:
        """The severity the alert already had when its history begins, if it was active."""
        alert = self.config.alerts.by_id()[alert_id]
        state = self.board.get(alert_id, INACTIVE)
        active = state.phase in (Phase.ACTIVE_UNACKED, Phase.ACTIVE_ACKED)
        first = next(iter(self.events_of(alert_id)), None)
        if first is None:
            return shown(alert, state) if active else None
        ends = first.kind in (EventKind.CLEARED, EventKind.ESCALATED)
        if ends or (first.kind is EventKind.ACKED and active):
            return first.severity or alert.severity
        return None

    def chart_window(self, chart: OpenChart, now: datetime) -> tuple[datetime, datetime]:
        """The time ``chart`` shows at ``now``."""
        if chart.at is not None:
            end = min(now, chart.at + chart.span / 2)
            return end - chart.span, end
        before = self._severity_before(chart.alert_id)
        return chart_window(self.events_of(chart.alert_id), before, now, chart.span)

    def _canvas(self, display_id: str) -> tuple[float, float]:
        """The canvas of the display's current page, which its chart is drawn on too."""
        display = self.config.displays[display_id]
        page = self.config.pages[self.selected[display_id]]
        target = Target(display.id, display.width, display.height)
        return page.width, canvas_height(page, target)

    def draw_chart(self, display_id: str) -> ChartDrawing:
        """The display's chart without its bottom strip, drawn again only when something
        on it has changed: a busy house updates every second."""
        chart = self.charts[display_id]
        data, size = chart.data, self._canvas(display_id)
        events = self.events_of(chart.alert_id)
        key = (
            chart.wants,
            chart.alerts,
            chart.page,
            data and data.taken,
            chart.failed,
            len(events),
            size,
        )
        drawn = self._drawn.get(display_id)
        if drawn is not None and drawn[0] == (self.version, key):
            return drawn[1]
        alert = self.config.alerts.by_id()[chart.alert_id]
        theme, defs = self.config.theme(display_id), self.config.defs
        count = len(chart.alerts)
        which = f"ALERT {chart.index + 1}/{count}" if count > 1 else ""
        if data is None:
            note = "HISTORY NOT AVAILABLE" if chart.failed else "LOADING"
            drawing = chart_note(alert, note, theme, size, which)
        else:
            full = Chart(
                alert,
                strips(alert, defs.held),
                data.recording,
                data.start,
                data.end,
                events,
                data.waits,
                self._severity_before(alert.id),
                self.tz,
            )
            drawing = draw_chart(full, theme, size, defs.style.key_height, chart.page, which)
        self._drawn[display_id] = ((self.version, key), drawing)
        return drawing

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
        leave it, and ``state`` from this view instead of the one at ``now``.
        A chart open on the display is drawn in place of its current page."""
        if page is None and (chart := self.charts.get(display_id)) is not None:
            _, _, theme, target, view, controls = self._inputs(display_id, now, None)
            size = self._canvas(display_id)
            strip = bottom_strip(size, theme, view, (), controls, as_of, self.config.defs.style)
            alert = self.config.alerts.by_id()[chart.alert_id]
            drawing = self.draw_chart(display_id)
            return chart_document(drawing, alert, theme, target, size, strip)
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
        if page is None and display_id in self.charts:
            size, style = self._canvas(display_id), self.config.defs.style
            zones = strip_zones(size, view, (), True, as_of is not None, style)
            return TouchMap(tuple(zones), *size, target.width_px, target.height_px)
        page_def = self.config.pages[page_id]
        keys, stamped = controls is not None, as_of is not None
        return touch_map(page_def, state, view, target, keys, stamped, self.config.defs.style)

    def states(self, display_id: str, now: datetime, page: str | None = None) -> PageStates:
        """The states on what :meth:`render` draws with the same arguments (a chart's
        are redrawn as it loads, so it has none)."""
        if page is None and display_id in self.charts:
            return PageStates((), ())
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
        chart = self.charts.get(display_id) if page is None else None
        if display.controls or chart is not None:
            urgent = most_urgent(self.board, self.config.alerts.alerts)
            alert_status = None if urgent is None else SEVERITY_STATUS[view.severity(urgent)]
            actions = self.actions(display_id, page)
            span = f"{chart.span // timedelta(hours=1)}H" if chart is not None else ""
            controls = Controls(alert_status, self.locked[display_id], actions, span)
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
        chart = self.charts.get(display_id) if page is None else None
        shows = chart and (chart.wants, chart.page, chart.failed, chart.data and chart.data.taken)
        return (
            self.version,
            page_id,
            shows,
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
