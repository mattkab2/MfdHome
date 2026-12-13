"""The alert catalogue (``mfdhome alerts``): every alert as a Markdown table row."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

from mfdhome.conditions.describe import duration, expression
from mfdhome.conditions.model import AnyOf
from mfdhome.config.build import Alerts
from mfdhome.model.alert import AlertDef
from mfdhome.model.binding import EntityRef

HEADER = (
    "| System | Alert | Sev | Tile | Hold | Condition |",
    "|---|---|---|---|---|---|",
)
INSTANCE = "{entity}"


def _entities(alert: AlertDef) -> set[str]:
    exprs = [alert.condition, alert.clear or AnyOf()]
    return {
        ref.entity_id
        for expr in exprs
        for term in expr.terms
        for cond in term.conditions
        for ref in cond.refs()
        if isinstance(ref, EntityRef)
    }


def _severity(alert: AlertDef) -> str:
    severities = sorted(
        {lv.severity for lv in alert.levels} or {alert.severity}, key=lambda s: s.rank
    )
    text = "/".join(s.value[0].upper() for s in severities)
    if alert.escalate:
        text += f", {alert.severity.above.value[0].upper()} after {duration(alert.escalate)}"
    return text + (", life safety" if alert.life_safety else "")


def _condition(alert: AlertDef, names: dict[str, str]) -> str:
    if alert.levels:
        text = "; ".join(
            f"{lv.severity.value[0].upper()}: {expression(lv.condition, names)}"
            for lv in alert.levels
        )
    else:
        text = expression(alert.condition, names)
    if alert.clear:
        text += f"; clears when {expression(alert.clear, names)}"
    return text


def _requires(alert: AlertDef) -> str:
    return f"; requires {', '.join(alert.requires)}" if alert.requires else ""


def _one_line(label: str) -> str:
    return label.replace("\n", " ")


def _tile(alert: AlertDef) -> str:
    labels = [_one_line(alert.label_at(lv.severity)) for lv in alert.levels] or [
        _one_line(alert.label)
    ]
    return ", ".join(dict.fromkeys(labels))


def _per_instance(
    group: Sequence[AlertDef], shorts: Sequence[str], value: Callable[[AlertDef], str]
) -> str:
    """One value when every instance agrees, else each instance's."""
    values = [value(a) for a in group]
    if len(set(values)) == 1:
        return values[0]
    return "; ".join(f"{s}: {v}" for s, v in zip(shorts, values, strict=True))


def _hold(alert: AlertDef) -> str:
    return duration(alert.hold) if alert.hold else ""


def _row(group: Sequence[AlertDef]) -> tuple[str, ...]:
    first = group[0]
    if first.tile is None:
        return (
            first.system,
            f"`{first.id}`",
            _severity(first),
            _tile(first),
            _hold(first),
            _condition(first, {}) + _requires(first),
        )
    tile = first.tile
    shorts = [_one_line(a.short)[len(tile.label) + 1 :] for a in group]
    sets = [_entities(a) for a in group]
    shared = set.intersection(*sets)
    # {entity} stands for an instance's own entity (one of them) when that makes
    # every instance's condition read the same; otherwise each reads its own
    names = [dict.fromkeys(s - shared, INSTANCE) if len(s - shared) == 1 else {} for s in sets]
    generic = {_condition(a, n) for a, n in zip(group, names, strict=True)}
    condition = (
        generic.pop()
        if len(generic) == 1
        else "; ".join(f"{s}: {_condition(a, {})}" for s, a in zip(shorts, group, strict=True))
    )
    return (
        first.system,
        f"`{tile.id}.*` ({', '.join(shorts)})",
        _per_instance(group, shorts, _severity),
        tile.label,
        _per_instance(group, shorts, _hold),
        condition + _requires(first),
    )


def _groups(alerts: Sequence[AlertDef]) -> Iterator[list[AlertDef]]:
    """Plain alerts alone, a parameterized alert's instances together (in order)."""
    seen: dict[str, list[AlertDef]] = {}
    for alert in alerts:
        if alert.tile is None:
            yield [alert]
        elif alert.tile.id not in seen:
            seen[alert.tile.id] = [a for a in alerts if a.tile == alert.tile]
            yield seen[alert.tile.id]


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def catalogue(alerts: Alerts) -> str:
    """The alerts as a Markdown table, by system (alerts.yaml order), one row per
    alert: a parameterized one lists its instances, ``{entity}`` standing for the
    entity each has of its own."""
    lines = list(HEADER)
    for system in alerts.systems:
        in_system = [a for a in alerts.alerts if a.system == system]
        for group in _groups(in_system):
            lines.append("| " + " | ".join(_cell(c) for c in _row(group)) + " |")
    return "\n".join(lines) + "\n"
