"""Held conditions: a named condition that changes only once its raw value has
held for a while (``for: {on: 45s, off: 90s}``), such as a furnace blower that
starts after the burner and runs on after it.

Pure: the caller keeps the :class:`HoldState` per condition, steps it on each
update with its own clock, and puts the shown values into the state snapshot
(:func:`held_states`), where a :class:`~mfdhome.conditions.model.HeldRef`
reads them. Rendering never sees the timing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from mfdhome.conditions.evaluate import HELD_PREFIX, EvalContext, holds
from mfdhome.conditions.model import AnyOf
from mfdhome.model.state import EntityState, StateSnapshot


def held_key(name: str) -> str:
    """The state snapshot key holding condition ``name``'s shown value."""
    return HELD_PREFIX + name


@dataclass(frozen=True)
class Held:
    """A held condition: ``when``, shown true ``on`` after it starts holding and
    false ``off`` after it stops."""

    when: AnyOf
    on: timedelta = timedelta(0)
    off: timedelta = timedelta(0)


@dataclass(frozen=True)
class HoldState:
    """What a held condition shows, and since when its raw value has differed."""

    shown: bool
    since: datetime | None = None


def step_held(
    held: Mapping[str, Held],
    state: StateSnapshot,
    previous: Mapping[str, HoldState],
    now: datetime,
) -> dict[str, HoldState]:
    """Each held condition's state at ``now``. A new one shows its raw value at once;
    a change shows once it has lasted the condition's ``on`` or ``off`` time, and a
    blip back in between restarts the wait."""
    ctx = EvalContext(state, now=now)
    out = {}
    for name, h in held.items():
        raw = holds(h.when, ctx)
        last = previous.get(name)
        if last is None or raw == last.shown:
            out[name] = HoldState(raw)
            continue
        since = last.since or now
        wait = h.on if raw else h.off
        out[name] = HoldState(raw) if now - since >= wait else HoldState(last.shown, since)
    return out


def next_change(held: Mapping[str, Held], states: Mapping[str, HoldState]) -> datetime | None:
    """When the first waiting held condition will change if its raw value stays."""
    times = [
        s.since + (held[name].off if s.shown else held[name].on)
        for name, s in states.items()
        if s.since is not None and name in held
    ]
    return min(times, default=None)


def held_states(states: Mapping[str, HoldState]) -> dict[str, EntityState]:
    """Shown values as snapshot entries (``on``/``off``) under :func:`held_key`."""
    return {held_key(name): EntityState("on" if s.shown else "off") for name, s in states.items()}
