"""Every entity a config refers to, and where."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator

from mfdhome.conditions.model import AnyOf, Rule
from mfdhome.config.load import Config
from mfdhome.mfd.strips import alert_refs
from mfdhome.model.alert import AlertDef
from mfdhome.model.binding import ConditionBinding, EntityRef, Statistic
from mfdhome.model.page import Element, GroupElement, LineElement, SymbolElement


def _in_expr(expr: AnyOf) -> Iterator[EntityRef]:
    for term in expr.terms:
        for cond in term.conditions:
            for ref in cond.refs():
                if isinstance(ref, EntityRef):
                    yield ref


def _in_rules(rules: Iterable[Rule]) -> Iterator[EntityRef]:
    for rule in rules:
        yield from _in_expr(rule.when)


def _in_element(element: Element) -> Iterator[EntityRef]:
    if isinstance(element, (SymbolElement, LineElement)):
        for ref in element.bind.values():
            if isinstance(ref, EntityRef):
                yield ref
            elif isinstance(ref, ConditionBinding):
                yield from _in_expr(ref.expr)
    if isinstance(element, (SymbolElement, LineElement, GroupElement)):
        yield from _in_rules(element.status.rules)
    if isinstance(element, LineElement) and element.flow:
        for expr in (element.flow.when, element.flow.gate):
            if expr is not None:
                yield from _in_expr(expr)
    if isinstance(element, GroupElement):
        for item in element.items:
            yield from _in_element(item)


def _refs(config: Config) -> Iterator[tuple[EntityRef, str]]:
    """Every entity reference in pages, alerts, links and named conditions, with where."""
    for page in config.pages.values():
        for element in page.elements:
            for ref in _in_element(element):
                yield ref, f"{page.id}:{element.id}"
    for alert in config.alerts.alerts:
        for expr in (alert.condition, alert.clear or AnyOf()):
            for ref in _in_expr(expr):
                yield ref, f"alert:{alert.id}"
    for name, expr in config.alerts.links.items():
        for ref in _in_expr(expr):
            yield ref, f"alerts:links.{name}"
    for name, expr in config.defs.conditions.items():
        for ref in _in_expr(expr):
            yield ref, f"defs:conditions.{name}"
    for name, held in config.defs.held.items():
        for ref in _in_expr(held.when):
            yield ref, f"defs:conditions.{name}"


def entity_uses(config: Config) -> dict[str, list[str]]:
    """entity_id -> where it is used (``page:element``, ``alert:id``, ``defs:...``)."""
    uses: defaultdict[str, list[str]] = defaultdict(list)
    for ref, where in _refs(config):
        uses[ref.entity_id].append(where)
    for logged in config.alerts.logged:
        uses[logged.entity_id].append("alerts:log")
    for entity_id in config.defs.stale_after.entities:
        uses[entity_id].append("defs:stale_after")
    for entity_id in config.defs.bridge_zero:
        uses[entity_id].append("defs:bridge_zero")
    return {k: sorted(set(v)) for k, v in sorted(uses.items())}


def statistics(config: Config) -> frozenset[tuple[str, Statistic]]:
    """Every (entity, statistic) the config reads, for the source to fetch."""
    return frozenset((r.entity_id, r.stat) for r, _ in _refs(config) if r.stat is not None)


def history_needs(config: Config, alert: AlertDef) -> dict[str, frozenset[str]]:
    """The entities whose history shows why ``alert`` was raised, each with the
    attributes it reads: those in its conditions and its links, and the others in
    their stale groups, whose reports keep them from going stale."""
    refs = list(alert_refs(alert, config.defs.held))
    for name in alert.requires:
        refs += _in_expr(config.alerts.links[name])
    needs: defaultdict[str, set[str]] = defaultdict(set)
    for ref in refs:
        needs[ref.entity_id] |= {ref.attribute} if ref.attribute else set()
    for group in config.defs.stale_after.groups:
        if group & needs.keys():
            for entity_id in group:
                needs[entity_id] |= set()
    return {k: frozenset(v) for k, v in sorted(needs.items())}
