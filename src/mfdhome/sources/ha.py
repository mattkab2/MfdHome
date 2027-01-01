"""Home Assistant client: a live state snapshot over HA's websocket API.

This is the only module that talks to Home Assistant. It keeps an in-memory
snapshot current and tells the caller which entities changed; everything else
works on snapshots. While disconnected the snapshot is empty, so every bound
element renders as unavailable rather than showing old values.

The access token is only ever sent in the auth message: it is never logged and
never leaves this process. Events going the other way (``fire_event``, for
notifications) wait in a queue while disconnected.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Collection, Mapping
from datetime import datetime
from typing import Any

import aiohttp

from mfdhome.model.binding import Statistic
from mfdhome.model.recording import Change, Recording
from mfdhome.model.state import EntityState, StateSnapshot, snapshot_from_ha_states
from mfdhome.sources.recording import changes_from_ha

logger = logging.getLogger(__name__)

#: Called with the entity ids that changed (``None``: the whole snapshot was replaced).
type OnChange = Callable[[frozenset[str] | None], Awaitable[None]]
#: The statistics to fetch: (entity, statistic) pairs.
type Wanted = Collection[tuple[str, Statistic]]

#: How often statistics are fetched again, and how often the wanted set is checked.
STATS_EVERY = 300.0
STATS_CHECK = 30.0
_CALENDAR = {"today": "day", "week": "week", "month": "month"}
#: Events kept for firing while disconnected; the oldest go first beyond this.
OUTBOX_LIMIT = 100


def statistic_request(request_id: int, entity_id: str, stat: Statistic) -> dict[str, Any]:
    """A ``recorder/statistic_during_period`` request for one statistic."""
    if stat.window in _CALENDAR:
        period: dict[str, Any] = {"calendar": {"period": _CALENDAR[stat.window]}}
    else:
        period = {"rolling_window": {"duration": {"seconds": int(stat.window.rstrip("s"))}}}
    return {
        "id": request_id,
        "type": "recorder/statistic_during_period",
        "statistic_id": entity_id,
        "types": [stat.kind],
        **period,
    }


def statistic_state(
    entity_id: str, stat: Statistic, result: object, states: StateSnapshot
) -> EntityState:
    """A statistic's value as a snapshot entry, in its entity's unit; unavailable when
    Home Assistant has none (no ``state_class``, no data yet in the window)."""
    value = result.get(stat.kind) if isinstance(result, Mapping) else None
    source = states.get(entity_id)
    unit = source.attributes.get("unit_of_measurement") if source else None
    attributes = {"unit_of_measurement": unit} if isinstance(unit, str) else {}
    return EntityState("unavailable" if value is None else str(value), attributes)


def history_request(
    request_id: int, entity_id: str, attributes: Collection[str], start: datetime, end: datetime
) -> dict[str, Any]:
    """A ``history/history_during_period`` request for one entity. Only an entity with
    ``attributes`` to keep is asked for with them, because they make the answer many
    times larger."""
    return {
        "id": request_id,
        "type": "history/history_during_period",
        "start_time": start.isoformat(),
        "end_time": end.isoformat(),
        "entity_ids": [entity_id],
        "significant_changes_only": False,
        "no_attributes": not attributes,
    }


def _history_changes(
    result: object,
    entity_id: str,
    attributes: Collection[str],
    states: StateSnapshot,
    start: datetime,
) -> tuple[Change, ...]:
    rows = result.get(entity_id, []) if isinstance(result, Mapping) else []
    now = states[entity_id].attributes if entity_id in states else {}
    return changes_from_ha(rows, now, attributes, start)


class HistoryError(Exception):
    """Home Assistant can't be asked for history, or refused."""


class AuthError(Exception):
    """Home Assistant rejected the access token."""


class ProtocolError(Exception):
    """Home Assistant sent something unexpected."""


def websocket_url(base_url: str) -> str:
    """``http://host:8123`` -> ``ws://host:8123/api/websocket`` (https -> wss). A
    websocket URL (``ws://supervisor/core/websocket`` in an add-on) is used as is."""
    base = base_url.rstrip("/")
    if base.startswith(("ws://", "wss://")):
        return base
    if base.startswith("https://"):
        base = "wss://" + base.removeprefix("https://")
    elif base.startswith("http://"):
        base = "ws://" + base.removeprefix("http://")
    return base + "/api/websocket"


class HomeAssistant:
    """A reconnecting connection to Home Assistant that mirrors entity states.

    ``snapshot`` is always safe to read: a fresh dict is swapped in on change,
    never mutated in place.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        session: aiohttp.ClientSession,
        *,
        min_backoff: float = 1.0,
        max_backoff: float = 60.0,
        statistics: Callable[[], Wanted] = frozenset,
    ) -> None:
        self.url = websocket_url(base_url)
        self._token = token
        self._session = session
        self._min_backoff = min_backoff
        self._max_backoff = max_backoff
        self._statistics = statistics
        self._states: dict[str, EntityState] = {}
        self._stat_requests: dict[int, tuple[str, Statistic]] = {}
        self._outbox: deque[tuple[str, dict[str, Any]]] = deque(maxlen=OUTBOX_LIMIT)
        self._outbox_ready = asyncio.Event()
        self._fired: set[int] = set()  # fire_event requests awaiting their result
        self._ids = itertools.count(100)
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        #: History requests awaiting their answer. One given up on stays until the
        #: answer arrives, so that it isn't taken for another's.
        self._history: dict[int, asyncio.Future[object]] = {}
        self.connected = False

    def __repr__(self) -> str:  # never show the token
        return f"HomeAssistant(url={self.url!r}, connected={self.connected})"

    @property
    def snapshot(self) -> StateSnapshot:
        """The current entity states (empty while disconnected)."""
        return self._states

    def fire_event(self, event_type: str, data: Mapping[str, Any]) -> None:
        """Fire ``event_type`` in Home Assistant with ``data``: now if connected, else
        once reconnected (the newest ``OUTBOX_LIMIT`` are kept). Never blocks."""
        self._outbox.append((event_type, dict(data)))
        self._outbox_ready.set()

    async def run(self, on_change: OnChange) -> None:
        """Mirror HA forever, reconnecting with exponential backoff.

        Returns only by cancellation; raises ``AuthError`` if the token is
        rejected (retrying would not help).
        """
        backoff = self._min_backoff
        while True:
            try:
                await self._session_loop(on_change)
                backoff = self._min_backoff  # clean close: reconnect promptly
            except AuthError:
                raise
            except (aiohttp.ClientError, ProtocolError, TimeoutError, ValueError) as exc:
                logger.warning("Home Assistant connection to %s lost: %s", self.url, exc)
            if self.connected or self._states:
                self.connected = False
                self._states = {}
                await on_change(None)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self._max_backoff)

    async def states_once(self, statistics: Wanted = ()) -> StateSnapshot:
        """Connect, fetch every state (and ``statistics``) once, and disconnect (for CLI
        commands)."""
        async with self._session.ws_connect(self.url) as ws:
            await self._authenticate(ws)
            await ws.send_json({"id": 1, "type": "get_states"})
            states = dict(snapshot_from_ha_states(await self._result(ws, 1)))
            for request_id, (entity_id, stat) in enumerate(sorted(statistics), 2):
                await ws.send_json(statistic_request(request_id, entity_id, stat))
                result = await self._result(ws, request_id, strict=False)
                states[stat.key(entity_id)] = statistic_state(entity_id, stat, result, states)
            return states

    async def history_once(
        self, entities: Mapping[str, Collection[str]], start: datetime, end: datetime
    ) -> Recording:
        """Connect, fetch ``entities``' history from ``start`` to ``end`` and disconnect.

        Each entity comes with the attributes to keep from its history. Entities
        are fetched one by one, and answers may be of any size.
        """
        async with self._session.ws_connect(self.url, max_msg_size=0) as ws:
            await self._authenticate(ws)
            await ws.send_json({"id": 1, "type": "get_states"})
            states = snapshot_from_ha_states(await self._result(ws, 1))
            changes = {}
            for request_id, (entity_id, attributes) in enumerate(sorted(entities.items()), 2):
                await ws.send_json(history_request(request_id, entity_id, attributes, start, end))
                result = await self._result(ws, request_id)
                changes[entity_id] = _history_changes(result, entity_id, attributes, states, start)
            return Recording(start, end, changes)

    async def history(
        self, entities: Mapping[str, Collection[str]], start: datetime, end: datetime
    ) -> Recording:
        """The same over the live connection, for the server. Raises ``HistoryError``
        when there is none or Home Assistant refuses; the caller limits the time.
        Neither a refusal nor giving up affects the connection."""
        changes = {}
        for entity_id, attributes in sorted(entities.items()):
            ws = self._ws
            if ws is None or not self.connected:
                raise HistoryError("not connected to Home Assistant")
            request_id = next(self._ids)
            answer: asyncio.Future[object] = asyncio.get_running_loop().create_future()
            self._history[request_id] = answer
            await ws.send_json(history_request(request_id, entity_id, attributes, start, end))
            result = await answer
            changes[entity_id] = _history_changes(
                result, entity_id, attributes, self._states, start
            )
        return Recording(start, end, changes)

    async def _session_loop(self, on_change: OnChange) -> None:
        # A day's history of a busy entity is larger than aiohttp's limit of 4 MB.
        async with self._session.ws_connect(self.url, heartbeat=30, max_msg_size=0) as ws:
            await self._authenticate(ws)
            logger.info("connected to Home Assistant at %s", self.url)
            # Subscribe before fetching, so no change can slip between the two.
            await ws.send_json({"id": 1, "type": "subscribe_events", "event_type": "state_changed"})
            await ws.send_json({"id": 2, "type": "get_states"})
            self._ids = itertools.count(100)
            self._ws = ws
            poll = asyncio.create_task(self._poll_statistics(ws))
            send = asyncio.create_task(self._send_events(ws))
            try:
                async for msg in ws:
                    if msg.type is not aiohttp.WSMsgType.TEXT:
                        break
                    await self._handle(msg.json(), on_change)
            finally:
                poll.cancel()
                send.cancel()
                self._stat_requests.clear()
                self._fired.clear()
                self._ws = None
                for answer in self._history.values():
                    if not answer.done():
                        answer.set_exception(HistoryError("connection to Home Assistant lost"))
                self._history.clear()

    async def _send_events(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Fire queued events in order; one that fails to send goes back to the front."""
        while True:
            await self._outbox_ready.wait()
            while self._outbox:
                event_type, data = self._outbox.popleft()
                request_id = next(self._ids)
                self._fired.add(request_id)
                message = {"type": "fire_event", "event_type": event_type, "event_data": data}
                try:
                    await ws.send_json({"id": request_id, **message})
                except BaseException:
                    self._outbox.appendleft((event_type, data))
                    raise
            self._outbox_ready.clear()

    async def _poll_statistics(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        """Ask for the wanted statistics every ``STATS_EVERY`` seconds, and as soon as
        the wanted set changes (a config reload). Results arrive in ``_handle``."""
        fetched: frozenset[tuple[str, Statistic]] = frozenset()
        last = -STATS_EVERY
        while True:
            wanted = frozenset(self._statistics())
            if wanted and (wanted != fetched or time.monotonic() - last >= STATS_EVERY):
                fetched, last = wanted, time.monotonic()
                for entity_id, stat in sorted(wanted):
                    request_id = next(self._ids)
                    self._stat_requests[request_id] = (entity_id, stat)
                    await ws.send_json(statistic_request(request_id, entity_id, stat))
            await asyncio.sleep(STATS_CHECK)

    async def _handle(self, message: Mapping[str, Any], on_change: OnChange) -> None:
        kind = message.get("type")
        requested = self._stat_requests.pop(message.get("id", -1), None)
        answer = self._history.pop(message.get("id", -1), None) if kind == "result" else None
        if answer is not None:
            if answer.done():  # given up on
                return
            if message.get("success"):
                answer.set_result(message.get("result"))
            else:
                answer.set_exception(HistoryError(f"refused: {message.get('error')}"))
        elif kind == "result" and message.get("id") in self._fired:
            self._fired.discard(message["id"])
            if not message.get("success"):  # e.g. a token without admin rights
                logger.warning("Home Assistant refused an event: %s", message.get("error"))
        elif kind == "result" and requested is not None:
            source, stat = requested
            result = message.get("result") if message.get("success") else None
            states = dict(self._states)
            states[stat.key(source)] = statistic_state(source, stat, result, states)
            self._states = states
            await on_change(frozenset({stat.key(source)}))
        elif kind == "result":
            if not message.get("success"):
                raise ProtocolError(f"request {message.get('id')} failed: {message.get('error')}")
            if message.get("id") == 2:  # every state; statistics already fetched stay
                stats = {k: v for k, v in self._states.items() if "#" in k}
                self._states = {**stats, **snapshot_from_ha_states(message.get("result") or [])}
                self.connected = True
                await on_change(None)
        elif kind == "event":
            data = (message.get("event") or {}).get("data") or {}
            entity_id = data.get("entity_id")
            if not isinstance(entity_id, str):
                return
            states = dict(self._states)
            new_state = data.get("new_state")
            if new_state is None:
                states.pop(entity_id, None)  # entity removed
            else:
                states.update(snapshot_from_ha_states([new_state]))
            self._states = states
            await on_change(frozenset({entity_id}))

    async def _authenticate(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        hello = await ws.receive_json()
        if hello.get("type") != "auth_required":
            raise ProtocolError(f"expected auth_required, got {hello.get('type')!r}")
        await ws.send_json({"type": "auth", "access_token": self._token})
        reply = await ws.receive_json()
        if reply.get("type") == "auth_invalid":
            raise AuthError(reply.get("message") or "access token rejected")
        if reply.get("type") != "auth_ok":
            raise ProtocolError(f"expected auth_ok, got {reply.get('type')!r}")

    @staticmethod
    async def _result(
        ws: aiohttp.ClientWebSocketResponse, request_id: int, strict: bool = True
    ) -> Any:
        """The result of request ``request_id``; a failure raises, or with ``strict``
        false gives ``None``."""
        while True:
            message = await ws.receive_json()
            if message.get("type") == "result" and message.get("id") == request_id:
                if not message.get("success"):
                    if strict:
                        raise ProtocolError(f"request failed: {message.get('error')}")
                    return None
                return message.get("result")
