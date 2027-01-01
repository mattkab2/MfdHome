"""What a strip chart of an alert shows: a strip for each value its conditions test."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from mfdhome.conditions.hold import Held
from mfdhome.conditions.model import AnyOf, Condition, HeldRef
from mfdhome.model.alert import AlertDef, Severity
from mfdhome.model.binding import EntityRef


@dataclass(frozen=True)
class Test:
    """One of an alert's conditions, and the lowest severity it raises (``None``: it
    clears the alert)."""

    condition: Condition
    severity: Severity | None


@dataclass(frozen=True)
class Strip:
    """A value, and the tests the alert makes on it."""

    ref: EntityRef
    tests: tuple[Test, ...]


def _conditions(expr: AnyOf, held: Mapping[str, Held]) -> Iterator[Condition]:
    """Each condition in ``expr``, a held one replaced by those it waits on, because
    Home Assistant has no history of its value."""
    for term in expr.terms:
        for condition in term.conditions:
            if not isinstance(condition.ref, HeldRef):
                yield condition
            elif condition.ref.name in held:
                yield from _conditions(held[condition.ref.name].when, held)


def alert_tests(alert: AlertDef, held: Mapping[str, Held]) -> list[Test]:
    """Every distinct condition of ``alert``, lowest level first, then ``clear``'s."""
    levels: list[tuple[AnyOf, Severity | None]] = [
        (lv.condition, lv.severity) for lv in sorted(alert.levels, key=lambda lv: lv.severity.rank)
    ] or [(alert.condition, alert.severity)]
    found: dict[Condition, Test] = {}
    for expr, severity in levels:
        for condition in _conditions(expr, held):
            found.setdefault(condition, Test(condition, severity))
    tests = list(found.values())
    if alert.clear is not None:
        clear = dict.fromkeys(_conditions(alert.clear, held))
        tests += [Test(condition, None) for condition in clear]
    return tests


def strips(alert: AlertDef, held: Mapping[str, Held]) -> tuple[Strip, ...]:
    """The strips of ``alert``'s chart, in the order its conditions name the values.

    A value that is only compared against has no strip of its own: it is the
    limit on the strip of the value it is compared with.
    """
    by_ref: dict[EntityRef, list[Test]] = {}
    for test in alert_tests(alert, held):
        if isinstance(test.condition.ref, EntityRef):
            by_ref.setdefault(test.condition.ref, []).append(test)
    return tuple(Strip(ref, tuple(tests)) for ref, tests in by_ref.items())


def alert_refs(alert: AlertDef, held: Mapping[str, Held]) -> tuple[EntityRef, ...]:
    """Every entity value ``alert`` reads, the compared ones included."""
    refs = (r for t in alert_tests(alert, held) for r in t.condition.refs())
    return tuple(dict.fromkeys(r for r in refs if isinstance(r, EntityRef)))
