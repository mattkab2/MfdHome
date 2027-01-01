"""Conditions as one line of text, for the alert catalogue (``mfdhome alerts``)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta

from mfdhome.conditions.model import (
    AllOf,
    AnyOf,
    Condition,
    HeldRef,
    Op,
    Operand,
    RefOperand,
    ValueRef,
)
from mfdhome.model.binding import EntityRef

_SYMBOLS = {Op.EQ: "=", Op.NE: "≠", Op.LT: "<", Op.LE: "≤", Op.GT: ">", Op.GE: "≥"}


def predicate(op: Op) -> str:
    """A comparison as its symbol; ``=`` and ``≠`` also stand for ``in`` and ``not in``."""
    return {**_SYMBOLS, Op.IN: "=", Op.NOT_IN: "≠"}.get(op, "")


def duration(value: timedelta) -> str:
    """``timedelta`` as the config writes it: ``90s``, ``5m``, ``2h``, ``7d``."""
    seconds = int(value.total_seconds())
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds and seconds % size == 0:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def _number(value: float) -> str:
    return f"{value:g}"


def _ref(ref: ValueRef, names: Mapping[str, str]) -> str:
    if isinstance(ref, HeldRef):
        return ref.name
    if not isinstance(ref, EntityRef):
        return ref.channel
    text = names.get(ref.entity_id, ref.entity_id)
    if ref.attribute:
        text += f"[{ref.attribute}]"
    if ref.stat:
        text += f" ({ref.stat.kind}/{ref.stat.window})"
    if ref.scale != 1:
        text += f" * {_number(ref.scale)}"
    return text


def _operand(operand: Operand, names: Mapping[str, str]) -> str:
    if isinstance(operand, RefOperand):
        text = _ref(operand.ref, names)
        if operand.scale != 1:
            text += f" * {_number(operand.scale)}"
        if operand.offset:
            text += f" {'+' if operand.offset > 0 else '-'} {_number(abs(operand.offset))}"
        return text
    if isinstance(operand, tuple):
        return ", ".join(_operand(v, names) for v in operand)
    if isinstance(operand, timedelta):
        return duration(operand)
    if isinstance(operand, float):
        return _number(operand)
    return str(operand)


def condition(cond: Condition, names: Mapping[str, str] | None = None) -> str:
    """One predicate: ``sensor.soc ≤ 25``, ``lock.door in (unlocked, open)``.

    ``names`` replaces entity ids (``<entity>`` for an instance's own)."""
    names = names or {}
    if isinstance(cond.ref, HeldRef):
        return f"{cond.ref.name} (held)"
    subject = _ref(cond.ref, names)
    match cond.op:
        case Op.IN | Op.NOT_IN:
            word = "in" if cond.op is Op.IN else "not in"
            return f"{subject} {word} ({_operand(cond.operand, names)})"
        case Op.BETWEEN:
            low, high = cond.operand if isinstance(cond.operand, tuple) else (cond.operand,) * 2
            return f"{subject} between {_operand(low, names)} and {_operand(high, names)}"
        case Op.UNAVAILABLE:
            return f"{subject} {'unavailable' if cond.operand else 'available'}"
        case Op.OLDER_THAN:
            return f"{subject} older than {_operand(cond.operand, names)}"
        case _:
            return f"{subject} {_SYMBOLS[cond.op]} {_operand(cond.operand, names)}"


def _all(term: AllOf, names: Mapping[str, str]) -> str:
    return " and ".join(condition(c, names) for c in term.conditions) or "always"


def expression(expr: AnyOf, names: Mapping[str, str] | None = None) -> str:
    """A whole condition: its terms joined by ``or``, each term's predicates by ``and``
    (parenthesized when both appear). Predicates every term shares are written once,
    in front: ``a and (b or c)``."""
    names = names or {}
    terms = expr.terms
    common: tuple[Condition, ...] = ()
    if len(terms) > 1:
        common = tuple(c for c in terms[0].conditions if all(c in t.conditions for t in terms))
        terms = tuple(AllOf(tuple(c for c in t.conditions if c not in common)) for t in terms)
    texts = [_all(t, names) for t in terms]
    if len(texts) > 1:
        texts = [
            f"({x})" if len(t.conditions) > 1 else x for x, t in zip(texts, terms, strict=True)
        ]
    text = " or ".join(texts) or "never"
    if not common:
        return text
    head = _all(AllOf(common), names)
    return f"{head} and ({text})" if len(texts) > 1 else f"{head} and {text}"
