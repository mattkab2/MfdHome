"""Scripted state sources for developing without Home Assistant.

A scenario is a starting snapshot plus timed steps that set or remove
entities and can drop and restore the "Home Assistant" connection; with a
``loop`` period it starts over. ``serve --scenario`` replays one in real time
(or ``speed`` times faster), exercising alerts, hold times, the banner and the
log end to end. Steps can also acknowledge, show a caption and move the clock
on (``advance``); ``actions`` are buttons that play their steps when pressed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from mfdhome.model.state import EntityState, StateSnapshot

logger = logging.getLogger(__name__)

#: Called with the entity ids that changed (``None``: the whole snapshot was replaced).
type OnChange = Callable[[frozenset[str] | None], Awaitable[None]]


class StateSource(Protocol):
    """Anything the server can take states from: Home Assistant, a file, a scenario."""

    @property
    def snapshot(self) -> StateSnapshot:
        """The current entity states."""
        ...

    @property
    def connected(self) -> bool:
        """Whether the source is reachable (alerts are frozen while it isn't)."""
        ...

    async def run(self, on_change: OnChange) -> None:
        """Keep the snapshot current, calling ``on_change`` after changes; runs until cancelled."""
        ...


#: What a step acknowledges: the alert the banner names, everything, or these ids.
type Ack = Literal["banner", "all"] | tuple[str, ...]


@dataclass(frozen=True)
class Step:
    """At ``at`` into the scenario: set and remove entities, and maybe (dis)connect;
    then maybe acknowledge (``ack``, on behalf of ``by``) and change the caption.

    Entities in ``keep`` keep the attributes they had (the step gave only a
    state, as most Home Assistant changes do); the others take the step's.
    """

    at: timedelta
    set: Mapping[str, EntityState] = field(default_factory=dict)
    remove: frozenset[str] = frozenset()
    connected: bool | None = None
    keep: frozenset[str] = frozenset()
    ack: Ack | None = None
    by: str = "scenario"
    caption: str | None = None  # "" clears it
    advance: timedelta = timedelta(0)  # the clock jumps on (holds, escalation)


@dataclass(frozen=True)
class Expectation:
    """What should hold ``at`` into a scenario: exactly the alerts in ``lit`` lit
    (``None``: not checked), at least those in ``includes``, and, when
    ``check_banner``, the banner naming ``banner`` (``None``: no banner)."""

    at: timedelta
    lit: frozenset[str] | None = None
    includes: frozenset[str] = frozenset()
    banner: str | None = None
    check_banner: bool = False


@dataclass(frozen=True)
class Button:
    """A scenario action: steps timed from when it is pressed (``serve``'s demo page)."""

    label: str
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class Scenario:
    """A starting snapshot and timed steps (sorted by time); ``loop`` restarts it.
    ``expect`` (sorted by time) is for ``mfdhome simulate``; ``actions`` are
    buttons for ``serve`` (not with ``loop``)."""

    base: StateSnapshot = field(default_factory=dict)
    steps: tuple[Step, ...] = ()
    loop: timedelta | None = None
    expect: tuple[Expectation, ...] = ()
    actions: Mapping[str, Button] = field(default_factory=dict)


def with_action(scenario: Scenario, name: str) -> Scenario:
    """``scenario`` with action ``name``'s steps played once, 1 s after its last step
    (``simulate`` and ``record`` of a demo button)."""
    offset = max((s.at for s in scenario.steps), default=timedelta(0)) + timedelta(seconds=1)
    pressed = (replace(s, at=s.at + offset) for s in scenario.actions[name].steps)
    return replace(scenario, steps=tuple(sorted((*scenario.steps, *pressed), key=lambda s: s.at)))


def unaged(states: StateSnapshot) -> StateSnapshot:
    """``states`` without report times, so nothing in them goes stale as a scenario's
    clock runs (a house dump's limits would gray out steady readings)."""
    return {k: EntityState(v.state, v.attributes) for k, v in states.items()}


def state_at(scenario: Scenario, elapsed: timedelta) -> tuple[StateSnapshot, bool]:
    """The snapshot and connection state ``elapsed`` into the scenario."""
    if scenario.loop is not None and scenario.loop > timedelta(0):
        elapsed = elapsed % scenario.loop
    states = dict(scenario.base)
    connected = True
    for step in scenario.steps:
        if step.at > elapsed:
            break
        for entity_id, new in step.set.items():
            old = states.get(entity_id)
            if entity_id in step.keep and old is not None:
                new = EntityState(new.state, old.attributes)
            states[entity_id] = new
        for entity_id in step.remove:
            states.pop(entity_id, None)
        if step.connected is not None:
            connected = step.connected
    return states, connected


class StaticSource:
    """A fixed snapshot (``serve --states``): always connected, never changes."""

    def __init__(self, snapshot: StateSnapshot) -> None:
        self._snapshot = snapshot

    @property
    def snapshot(self) -> StateSnapshot:
        """The fixed states."""
        return self._snapshot

    @property
    def connected(self) -> bool:
        """Always connected."""
        return True

    async def run(self, on_change: OnChange) -> None:
        """Announce the snapshot once, then wait to be cancelled."""
        await on_change(None)
        await asyncio.Event().wait()


#: Called after a step that acknowledges has been applied to the states.
type OnStep = Callable[[Step], None]


class ScenarioSource:
    """Plays a scenario in real time, or ``speed`` times faster (``serve --scenario``).

    Its :meth:`clock` is the scenario's: it runs ``speed`` times faster than
    real time and jumps on at an ``advance`` step; the server judges holds and
    escalation by it. While "disconnected" the snapshot is empty, as with the
    real Home Assistant client. Report times in the starting states are
    dropped (:func:`unaged`). :meth:`press` plays an action's steps from now;
    :meth:`reset` starts over (the clock keeps running forward). ``on_step`` is
    called for each step that acknowledges, once its states apply.
    """

    def __init__(
        self,
        scenario: Scenario,
        speed: float = 1.0,
        start: datetime | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if speed <= 0:
            raise ValueError("speed must be above 0")
        self.scenario = replace(scenario, base=unaged(scenario.base))
        self.speed = speed
        self.on_step: OnStep | None = None
        self._monotonic = monotonic
        self._start = start or datetime.now(UTC)
        self._t0 = monotonic()
        self._wake = asyncio.Event()
        self._begin()

    def _begin(self) -> None:
        self._advanced = timedelta(0)
        self._pressed: list[Step] = []
        self._done: timedelta | None = None  # applied up to (None: nothing yet)
        self.caption: str | None = None
        self._states, self._connected = state_at(self.scenario, timedelta(0))

    @property
    def snapshot(self) -> StateSnapshot:
        """The states at the current point in the scenario (empty while disconnected)."""
        return self._states if self._connected else {}

    @property
    def connected(self) -> bool:
        """Whether the scenario currently has Home Assistant connected."""
        return self._connected

    def elapsed(self) -> timedelta:
        """Scenario time since the start (or the last reset)."""
        return timedelta(seconds=(self._monotonic() - self._t0) * self.speed)

    def clock(self) -> datetime:
        """The scenario's time now: the start, plus scenario time, plus every advance."""
        return self._start + self.elapsed() + self._advanced

    def press(self, name: str) -> bool:
        """Play action ``name``'s steps, timed from now; false if there is none."""
        button = self.scenario.actions.get(name)
        if button is None:
            return False
        now = max(self.elapsed(), (self._done or timedelta(0)) + timedelta(microseconds=1))
        self._pressed += [replace(s, at=now + s.at) for s in button.steps]
        self._pressed.sort(key=lambda s: s.at)
        self._wake.set()
        return True

    def reset(self) -> None:
        """Start the scenario over: its starting states, no actions, no caption. The
        clock carries on from where it is (it never runs backwards)."""
        self._start = self.clock()
        self._t0 = self._monotonic()
        self._begin()
        self._wake.set()

    def _timeline(self) -> Scenario:
        if not self._pressed:
            return self.scenario
        steps = sorted((*self.scenario.steps, *self._pressed), key=lambda s: s.at)
        return replace(self.scenario, steps=tuple(steps))

    def _due(self, after: timedelta | None, upto: timedelta) -> Iterator[tuple[timedelta, Step]]:
        """Steps (with their time) after ``after`` and up to ``upto``, a looping
        scenario's in every pass."""
        steps, loop = self._timeline().steps, self.scenario.loop
        low = after if after is not None else -timedelta(seconds=1)
        period, passes = timedelta(0), range(1)
        if loop is not None and loop > timedelta(0):
            period, passes = loop, range(max(0, int(low / loop)), int(upto / loop) + 2)
        for k in passes:
            for step in steps:
                at = step.at + period * k
                if low < at <= upto:
                    yield at, step

    def _next(self) -> timedelta | None:
        """When the next step is due (``None``: never)."""
        after = self._done if self._done is not None else -timedelta(seconds=1)
        loop = self.scenario.loop
        horizon = after + (2 * loop if loop is not None else timedelta(days=3650))
        return next((at for at, _ in self._due(after, horizon)), None)

    def apply(self) -> None:
        """Bring the states up to now: apply every step due, then call ``on_step``
        for those that acknowledge."""
        now = self.elapsed()
        due = sorted(self._due(self._done, now), key=lambda item: item[0])
        for _, step in due:
            self._advanced += step.advance
            if step.caption is not None:
                self.caption = step.caption or None
        self._done = now
        self._states, self._connected = state_at(self._timeline(), now)
        if due:
            logger.info("scenario at %s", now)
        for _, step in due:
            if step.ack is not None and self.on_step is not None:
                self.on_step(step)

    async def run(self, on_change: OnChange) -> None:
        """Play the scenario, looping if it loops; pressed actions and resets wake it."""
        while True:
            self.apply()
            await on_change(None)
            due = self._next()
            wait = None
            if due is not None:
                wait = max(0.0, (due - self.elapsed()).total_seconds() / self.speed)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), wait)
            self._wake.clear()
