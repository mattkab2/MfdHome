"""One alert run over recorded states: when it would have been raised and cleared.

The runtime is the server's, so holds, links, staleness and zero bridging work
as they do live. Nobody acknowledges anything in a replay, and an alert that
has cleared is dismissed at once, so that it starts afresh when it is raised
again.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from mfdhome.config.inventory import history_needs
from mfdhome.config.load import Config
from mfdhome.mfd.alerts import Phase, evaluate_alerts, frozen_alerts, shown, step
from mfdhome.mfd.history import AlertEvent, EventKind
from mfdhome.mfd.strips import alert_refs
from mfdhome.model.alert import AlertDef, Severity
from mfdhome.model.recording import Change, Recording
from mfdhome.model.state import EntityState
from mfdhome.server.runtime import Runtime
from mfdhome.simulate import TICK

_MISSING = EntityState("unavailable")


@dataclass(frozen=True)
class Replay:
    """What a replay found.

    ``recording`` holds the values as the alert read them, with stale ones
    missing and bridged zeros filled. ``waits`` are the times its condition
    held before it was raised, the last one possibly still running. ``before``
    is the severity it already had when the recording starts (``None``: none).
    """

    recording: Recording
    events: tuple[AlertEvent, ...]
    waits: tuple[tuple[datetime, datetime], ...]
    before: Severity | None


def _raised_at_start(runtime: Runtime, alert: AlertDef, now: datetime) -> Severity | None:
    """Put ``alert`` on the board if its condition holds already. When it began to is
    unknown, so its hold counts as over and no event is kept."""
    alerts, links = (alert,), runtime.config.alerts.links
    frozen = frozen_alerts(alerts, links, runtime.state, now)
    levels = evaluate_alerts(alerts, runtime.state, now=now)
    runtime.board = step({}, alerts, levels, now, frozen)
    runtime.pending, runtime.history = {}, []
    state = runtime.board.get(alert.id)
    return shown(alert, state) if state else None


def replay(config: Config, alert: AlertDef, recording: Recording, tick: timedelta = TICK) -> Replay:
    """Run ``alert`` over ``recording``: at each change, and on the server's tick
    between them, when holds and limits on age run out."""
    alone = replace(config.alerts, alerts=(alert,), logged=())
    only = replace(config, pages={}, displays={}, alerts=alone)
    runtime = Runtime(only, keep=timedelta(days=36500))
    keys = [ref.key for ref in alert_refs(alert, config.defs.held)]
    read: dict[str, list[Change]] = {key: [] for key in keys}
    needs = history_needs(config, alert)
    queue = sorted(
        ((at, e, s) for e in needs for at, s in recording.changes.get(e, ())),
        key=lambda change: change[0],
    )
    raw: dict[str, EntityState] = {}
    waits: list[tuple[datetime, datetime]] = []
    before: Severity | None = None
    now, done = recording.start, 0
    while True:
        while done < len(queue) and queue[done][0] <= now:
            _, entity_id, state = queue[done]
            raw[entity_id] = state
            done += 1
        waiting, seen = runtime.pending.get(alert.id), len(runtime.history)
        runtime.update(dict(raw), now)
        if now == recording.start:
            before = _raised_at_start(runtime, alert, now)
        rose = {EventKind.RAISED, EventKind.ESCALATED}
        if waiting and any(e.kind in rose for e in runtime.history[seen:]):
            waits.append((waiting, now))
        _record(read, runtime.state, now)
        current = runtime.board.get(alert.id)
        if current is not None and current.phase is Phase.CLEARED_UNACKED:
            runtime.board = {}
        if now >= recording.end:
            break
        upcoming = [now + tick, recording.end]
        if done < len(queue):
            upcoming.append(queue[done][0])
        if (due := runtime.next_change()) is not None and due > now:
            upcoming.append(due)
        now = min(upcoming)
    if (waiting := runtime.pending.get(alert.id)) and alert.id not in runtime.board:
        waits.append((waiting, recording.end))
    as_read = Recording(recording.start, recording.end, {k: tuple(v) for k, v in read.items()})
    return Replay(as_read, tuple(runtime.history), tuple(waits), before)


def _record(
    read: Mapping[str, list[Change]], states: Mapping[str, EntityState], now: datetime
) -> None:
    for key, changes in read.items():
        state = states.get(key, _MISSING)
        last = changes[-1][1] if changes else None
        if last is None or (state.state, state.attributes) != (last.state, last.attributes):
            changes.append((now, state))
