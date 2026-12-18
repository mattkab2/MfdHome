"""``mfdhome simulate``: a scenario through the runtime on a simulated clock.

The runtime is the server's (holds, latching, escalation, links, the board's
history), updated at every step and expectation and on the server's tick, so
timing matches the live system. Readings don't age: a sensor going quiet is
written into the scenario (``unavailable``, ``remove``). An ``advance`` step
moves the clock on without playing the time between. Actions (buttons) are
for ``serve``; a simulation leaves them out.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from mfdhome.config.load import Config
from mfdhome.mfd.alerts import Phase, most_urgent
from mfdhome.mfd.history import AlertEvent, EventKind
from mfdhome.model.alert import AlertDef
from mfdhome.model.state import StateSnapshot
from mfdhome.server.runtime import Runtime
from mfdhome.sources.scenario import Expectation, Scenario, Step, state_at, unaged

#: How often the server re-evaluates without a change (``server.app.feed``).
TICK = timedelta(seconds=30)


@dataclass(frozen=True)
class Line:
    """One line of a simulation's output, ``at`` into the scenario."""

    at: timedelta
    text: str
    failed: bool = False


@dataclass(frozen=True)
class Simulation:
    """What a scenario did: its timeline, and how many expectations failed."""

    lines: tuple[Line, ...]
    failures: int

    def __str__(self) -> str:
        lines = (f"{elapsed(line.at):>10}  {line.text}" for line in self.lines)
        return "\n".join(lines) or "no alert changes"


def elapsed(at: timedelta) -> str:
    """``1:02:03``, ``2d 0:00:30``: time into the scenario."""
    seconds = int(at.total_seconds())
    days, seconds = divmod(seconds, 86400)
    clock = f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"
    return f"{days}d {clock}" if days else clock


def unknown_ids(config: Config, scenario: Scenario) -> list[str]:
    """Alert ids that the scenario's acknowledgements and expectations name but the
    config doesn't define."""
    known = config.alerts.by_id()
    named = [i for s in scenario.steps if isinstance(s.ack, tuple) for i in s.ack]
    for e in scenario.expect:
        named += [*(e.lit or ()), *e.includes, *([e.banner] if e.banner else [])]
    return sorted({i for i in named if i not in known})


def _ambient(config: Config, base: StateSnapshot, start: datetime) -> frozenset[str]:
    """Alerts already raised or holding in the starting states alone (a house dump
    with a long hold running): they don't keep a simulation going."""
    runtime = Runtime(config)
    runtime.update(unaged(base), start)
    return frozenset(runtime.pending) | frozenset(runtime.board)


def _settles(
    runtime: Runtime, alerts: Iterable[AlertDef], now: datetime, ambient: frozenset[str]
) -> datetime | None:
    """When the board may next change with nothing else happening: a hold running
    out, an active alert reaching its escalation (``None``: never). ``ambient``
    alerts don't count."""
    alerts = [a for a in alerts if a.id not in ambient]
    times = [start + a.hold for a in alerts if (start := runtime.pending.get(a.id))]
    for a in alerts:
        state = runtime.board.get(a.id)
        if not (a.escalate and state and state.since) or state.phase is Phase.CLEARED_UNACKED:
            continue
        if state.since + a.escalate > now:
            times.append(state.since + a.escalate)
    return min(times, default=None)


def _event(event: AlertEvent, known: dict[str, AlertDef]) -> str:
    if event.kind is EventKind.STATE:
        return f"LOGGED    {event.entity_id}: {event.state}"
    if event.alert_id is None:
        return event.kind.value.replace("_", " ").upper()
    alert = known[event.alert_id]
    severity = (event.severity or alert.severity).value.upper()
    text = f"{event.kind.value.upper():<9} {severity:<8} {event.alert_id}"
    if event.kind is EventKind.ACKED:
        return f"{text} by {event.by}"
    return f"{text}: {alert.message_at(event.severity or alert.severity)}"


def _check(expect: Expectation, lit: frozenset[str], banner: str | None) -> Iterator[str]:
    """What's wrong at an expectation (nothing: it holds)."""
    if expect.lit is not None and lit != expect.lit:
        extra, missing = sorted(lit - expect.lit), sorted(expect.lit - lit)
        yield f"lit: also {', '.join(extra) or '-'}; missing {', '.join(missing) or '-'}"
    if missing := sorted(expect.includes - lit):
        yield f"includes: missing {', '.join(missing)}"
    if expect.check_banner and banner != expect.banner:
        yield f"banner: expected {expect.banner or 'none'}, got {banner or 'none'}"


@dataclass(frozen=True)
class Moment:
    """One evaluation of a played scenario: ``at`` into it, the clock ``now`` (with
    every ``advance``), the steps applied then, and the history before them."""

    at: timedelta
    now: datetime
    steps: tuple[Step, ...]
    seen: int  # len(runtime.history) before this moment


def play(
    config: Config,
    scenario: Scenario,
    start: datetime,
    until: timedelta | None = None,
    tick: timedelta = TICK,
) -> Iterator[tuple[Moment, Runtime]]:
    """Play ``scenario`` once (no loop) from ``start`` through a fresh runtime, yielding
    after each evaluation: every step and expectation, and the server's tick between.
    It runs until ``until``, or until its last step or expectation and then whatever
    holds and escalations that leaves running have played out (except those already
    running in its starting states). Steps acknowledge and set the runtime's caption."""
    scenario = replace(scenario, loop=None)
    alerts = config.alerts.alerts
    runtime = Runtime(config, keep=timedelta(days=36500))
    ambient = _ambient(config, scenario.base, start)
    marks = sorted({s.at for s in scenario.steps} | {e.at for e in scenario.expect})
    last = until if until is not None else max(marks, default=timedelta(0))
    at = advanced = timedelta(0)
    while True:
        steps = tuple(s for s in scenario.steps if s.at == at)
        advanced += sum((s.advance for s in steps), timedelta(0))
        now = start + at + advanced
        states, connected = state_at(scenario, at)
        seen = len(runtime.history)
        runtime.update(unaged(states) if connected else {}, now, connected)
        for step in steps:
            if step.ack is not None:
                runtime.acknowledge_step(step.ack, step.by, now)
            if step.caption is not None:
                runtime.caption = step.caption or None
        yield Moment(at, now, steps, seen), runtime
        upcoming = [m for m in marks if at < m <= last]
        if until is not None and until > at:
            upcoming.append(until)
        elif until is None and at >= last and (settles := _settles(runtime, alerts, now, ambient)):
            upcoming.append(settles - start - advanced)
        if (due := runtime.next_change()) is not None:  # a held condition changes
            due_at = due - start - advanced
            if due_at > at and (until is None or due_at <= until):
                upcoming.append(due_at)
        if not upcoming:
            return
        at = min(min(upcoming), at + tick)


def simulate(
    config: Config,
    scenario: Scenario,
    start: datetime,
    until: timedelta | None = None,
    tick: timedelta = TICK,
) -> Simulation:
    """Play ``scenario`` (see :func:`play`) and describe what happened: each change,
    the banner, and how its expectations fared."""
    alerts = config.alerts.alerts
    known = dict(config.alerts.by_id())
    lines: list[Line] = []
    failures = 0
    banner: str | None = None
    for moment, runtime in play(config, scenario, start, until, tick):
        at = moment.at
        lines += [Line(at, f'"{s.caption}"') for s in moment.steps if s.caption is not None]
        lines += [Line(at, _event(e, known)) for e in runtime.history[moment.seen :]]
        urgent = most_urgent(runtime.board, alerts)
        if (urgent.id if urgent else None) != banner:
            banner = urgent.id if urgent else None
            lines.append(Line(at, f"BANNER    {banner or 'none'}"))
        lit = frozenset(i for i, s in runtime.board.items() if s.phase.lit)
        for expect in (e for e in scenario.expect if e.at == at):
            problems = list(_check(expect, lit, banner))
            failures += bool(problems)
            text = "; ".join(problems) if problems else "as expected"
            lines.append(Line(at, f"EXPECT    {text}", bool(problems)))
    return Simulation(tuple(lines), failures)
