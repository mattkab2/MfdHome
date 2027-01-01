"""Loading the data of the strip charts that displays have open.

A chart opens at once and reads LOADING while its history is fetched, run through
the alert (``mfdhome.replay``, in a worker thread, because a busy day takes
seconds on a Raspberry Pi) and thinned to what a display can show. It is fetched
again at the display's ``refresh`` while it reaches the present, and when its
alert changes. Nothing that fails here reaches the connection to Home Assistant
or the displays' pages: the chart says so, and is tried again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from datetime import datetime, timedelta
from itertools import pairwise

from mfdhome.config.inventory import history_needs
from mfdhome.config.load import Config
from mfdhome.mfd.strips import alert_refs
from mfdhome.model.alert import AlertDef
from mfdhome.model.recording import Recording, thinned
from mfdhome.replay import Replay, replay
from mfdhome.server.runtime import ChartData, OpenChart, Runtime

logger = logging.getLogger(__name__)

#: Fetches history: (entity id -> the attributes to keep, start, end).
type FetchHistory = Callable[
    [Mapping[str, frozenset[str]], datetime, datetime], Awaitable[Recording]
]

#: How long Home Assistant may take to answer.
TIMEOUT = 20.0
#: An open chart is fetched again no sooner than this.
SOONEST = timedelta(seconds=30)
#: Time fetched before a chart's start, beyond the alert's hold, so that a hold
#: that began before it is seen whole.
LEAD = timedelta(minutes=5)
#: Columns of time that keep their extremes; about the width of a strip on the canvas.
COLUMNS = 700


def _prepare(
    config: Config, alert: AlertDef, recording: Recording, start: datetime, end: datetime
) -> Replay:
    """The replay of ``alert``, with its readings thinned for a chart of that time."""
    played = replay(config, alert, recording)
    refs = alert_refs(alert, config.defs.held)
    # An attribute's extremes can't be told from the state's, and its changes are few.
    plain = {r.key for r in refs} - {r.key for r in refs if r.attribute}
    slim = thinned(played.recording, plain, start, end, COLUMNS)
    return Replay(slim, played.events, played.waits, played.before)


class ChartLoader:
    """Keeps each open chart's data current. ``ready`` is called with a display's id
    when there is something new to show on it."""

    def __init__(
        self,
        runtime: Runtime,
        fetch: FetchHistory | None,
        ready: Callable[[str], Awaitable[None]],
    ) -> None:
        self.runtime = runtime
        self.fetch = fetch
        self._ready = ready
        self._jobs: dict[str, tuple[object, asyncio.Task[None]]] = {}
        self._tried: dict[str, tuple[int, datetime]] = {}  # the alert's events then, and when

    def update(self, now: datetime, unseen: Collection[str] = ()) -> None:
        """Start loading whatever the open charts need at ``now``, and stop loading
        for those closed since or showing something else. Nothing is started for the
        displays in ``unseen``."""
        for display_id, (wants, job) in list(self._jobs.items()):
            chart = self.runtime.charts.get(display_id)
            if job.done() or chart is None or chart.wants != wants:
                job.cancel()
                del self._jobs[display_id]
        for display_id, chart in self.runtime.charts.items():
            if display_id in unseen:
                continue
            events = len(self.runtime.events_of(chart.alert_id))
            if display_id in self._jobs or not self._due(display_id, chart, events, now):
                continue
            self._tried[display_id] = (events, now)
            job = asyncio.create_task(self._load(display_id, chart, events, now))
            self._jobs[display_id] = (chart.wants, job)

    def _due(self, display_id: str, chart: OpenChart, events: int, now: datetime) -> bool:
        data = chart.data
        if data is None and not chart.failed:
            return True  # just opened, or its span changed
        seen, at = self._tried[display_id]
        if events != seen:
            return True
        refresh = self.runtime.config.displays[display_id].refresh or SOONEST
        if now - at < max(refresh, SOONEST, chart.span / COLUMNS):
            return False
        return data is None or data.end >= data.taken  # the past doesn't change

    async def _load(self, display_id: str, chart: OpenChart, events: int, now: datetime) -> None:
        runtime, config = self.runtime, self.runtime.config
        alert = config.alerts.by_id()[chart.alert_id]
        start, end = runtime.chart_window(chart, now)
        data, count = None, 0
        times = [time.perf_counter()]
        try:
            if self.fetch is not None:
                needs = history_needs(config, alert)
                async with asyncio.timeout(TIMEOUT):
                    recording = await self.fetch(needs, start - alert.hold - LEAD, end)
                times.append(time.perf_counter())
                count = sum(map(len, recording.changes.values()))
                if recording.end > recording.start:
                    played = await asyncio.to_thread(_prepare, config, alert, recording, start, end)
                    data = ChartData(played.recording, played.waits, start, end, now, events)
        except Exception as exc:
            logger.warning("no history for the chart of %s: %s", alert.id, exc or repr(exc))
        times.append(time.perf_counter())
        runtime.chart_loaded(display_id, chart.wants, data)
        current = runtime.charts.get(display_id)
        if data is not None and current is not None and current.wants == chart.wants:
            runtime.draw_chart(display_id)  # kept until it is sent
            times.append(time.perf_counter())
            spent = [after - before for before, after in pairwise(times)]
            line = "chart of %s: %d changes fetched in %.2fs, read in %.2fs, drawn in %.2fs"
            logger.info(line, alert.id, count, *spent)
        with contextlib.suppress(ConnectionError):  # a browser that just left
            await self._ready(display_id)

    async def wait(self, display_id: str, timeout: float) -> None:
        """Wait for the display's chart, if one is loading, up to ``timeout`` seconds."""
        if (job := self._jobs.get(display_id)) is not None:
            await asyncio.wait({job[1]}, timeout=timeout)

    async def close(self) -> None:
        """Stop loading (when the server shuts down)."""
        jobs = [job for _, job in self._jobs.values()]
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.wait(jobs)
        self._jobs.clear()
