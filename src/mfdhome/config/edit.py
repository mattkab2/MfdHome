"""Changing a page's YAML text for the config builder, keeping its comments."""

from __future__ import annotations

import io
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import count
from typing import Any

from pydantic import BaseModel
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from mfdhome.config import schema
from mfdhome.config.build import Alerts, Defs
from mfdhome.layout.anchors import anchor_names
from mfdhome.symbols.format import FORMATS
from mfdhome.symbols.registry import LINE_CHANNELS, REGISTRY, SymbolSpec, glyph_spec

type YamlPath = tuple[str | int, ...]

#: What a new symbol's channels are bound to, until someone picks an entity.
TODO_ENTITY = "sensor.todo"

#: How far down and to the right of an element its copy goes.
COPY_OFFSET = 20

#: New elements that aren't symbols, in the middle of a default page.
_TEMPLATES: Mapping[str, dict[str, Any]] = {
    "node": {"at": [500, 300]},
    "text": {"at": [500, 300], "text": "TEXT"},
    "group": {
        "at": [440, 270],
        "grid": {"columns": 2},
        "item_defaults": {"type": "gauge"},
        "items": [{"id": i, "bind": {"value": TODO_ENTITY}} for i in ("a", "b")],
    },
    "alert_panel": {"at": [30, 54], "size": [940, 502]},
    "alert_log": {"at": [40, 56], "size": [920, 480]},
    "room": {"name": "ROOM", "points": [[400, 200], [600, 200], [600, 400], [400, 400]]},
    "wall": {"points": [[400, 300], [600, 300]]},
}

#: The schema of each type of element that isn't a symbol.
_MODEL_OF: Mapping[str, type[BaseModel]] = {
    "line": schema.LineModel,
    "text": schema.TextModel,
    "node": schema.NodeModel,
    "tile": schema.TileModel,
    "room": schema.RoomModel,
    "wall": schema.WallModel,
    "alert_log": schema.LogModel,
    "alert_panel": schema.AlertPanelModel,
    "group": schema.GroupModel,
    "enclosure": schema.EnclosureModel,
}
_MODELS: tuple[type[BaseModel], ...] = (schema.PageModel, schema.SymbolModel, *_MODEL_OF.values())


@dataclass(frozen=True)
class Handle:
    """A coordinate in a page's YAML: the element it belongs to, where it is written
    (the path from the page's root) and its value."""

    element: str
    path: YamlPath
    at: tuple[float, float]


def _yaml() -> YAML:
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 1_000_000  # never wrap a line
    return yaml


def _is_point(value: object) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(n, int | float) for n in value)
    )


def _coordinates(element: dict[str, Any]) -> Iterator[YamlPath]:
    for key in ("at", "label_at", "from", "to"):
        if _is_point(element.get(key)):
            yield (key,)
    for key in ("via", "points"):
        for i in range(len(element.get(key) or ())):
            yield key, i


def outline(text: str) -> tuple[list[dict[str, Any]], list[Handle], dict[str, list[str]]]:
    """What a valid page's text holds: each top-level element's id, first line (from 1)
    and, for a line, the elements or ports it joins (``None`` for a coordinate); every
    coordinate; and the names in the page's own ``defs``, by kind."""
    page = _yaml().load(text)
    raw: Any = page.get("elements") or []
    elements, handles = [], []
    for i, element in enumerate(raw):
        name = str(element["id"])
        ends = [e if isinstance(e := element.get(k), str) else None for k in ("from", "to")]
        elements.append({"id": name, "line": raw.lc.item(i)[0] + 1, "ends": ends})
        for path in _coordinates(element):
            value = element
            for part in path:
                value = value[part]
            at = (float(value[0]), float(value[1]))
            handles.append(Handle(name, ("elements", i, *path), at))
    names = {kind: list(defined) for kind, defined in (page.get("defs") or {}).items()}
    return elements, handles, names


#: An emptied ``via``, with what separates it from the keys around it.
_NO_VIA = re.compile(r"^ *via: \[\].*\n|via: \[\], |, via: \[\]", re.MULTILINE)


def change(text: str, changes: Iterable[tuple[Sequence[str | int], list[Any]]]) -> str:
    """``text`` with the coordinate, or a line's ``via``, at each path set to a value.
    The YAML is written again in the file's own list indentation: comments stay, and
    an element in ``{...}`` over several lines is joined into one."""
    yaml = _yaml()
    page = yaml.load(text)
    for (*parents, key), value in changes:
        node = page
        for part in parents:
            node = node[part]
        if key == "via" and key not in node:
            node.insert(list(node).index("to"), key, _flow([]))
        node[key][:] = _flow(value)
    # Deleting an empty 'via' as YAML would take the comments below it along.
    return _NO_VIA.sub("", _written(yaml, page))


def _written(yaml: YAML, page: Any) -> str:
    dash = page["elements"].lc.col
    dash = 2 if dash is None else dash  # a list made here
    yaml.indent(mapping=2, sequence=dash + 2, offset=dash)
    out = io.StringIO()
    yaml.dump(page, out)
    return out.getvalue()


def _flow(value: Any) -> Any:
    """``value`` written as ``{...}`` and ``[...]``."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if not isinstance(value, dict | list):
        return value
    node: Any = CommentedMap() if isinstance(value, dict) else CommentedSeq()
    node.fa.set_flow_style()
    if isinstance(value, dict):
        node.update({k: _flow(v) for k, v in value.items()})
    else:
        node.extend(_flow(v) for v in value)
    return node


def template(kind: str, defs: Defs, alerts: Alerts) -> dict[str, Any]:
    """The keys, besides its id and type, of a new element that loads as it is. A
    symbol's required and primary channels are bound to ``TODO_ENTITY``."""
    if kind in _TEMPLATES:
        return _TEMPLATES[kind]
    if kind == "tile":
        return {"at": [500, 300], "system": next(iter(alerts.systems), "SYSTEM")}
    glyph = defs.glyphs.get(kind)
    spec = REGISTRY[kind] if glyph is None else glyph_spec(glyph)
    needed = [c for c in spec.channels if c in spec.required or c == spec.primary]
    bind = {"bind": dict.fromkeys(needed, TODO_ENTITY)} if needed else {}
    return {"at": [500, 300], **bind}


def add(text: str, kind: str, keys: Mapping[str, Any]) -> str:
    """``text`` with an element of type ``kind`` at the end, one key per line, with
    ``keys`` and an unused id."""
    yaml = _yaml()
    page = yaml.load(text)
    if not page.get("elements"):
        page["elements"] = CommentedSeq()
    element = CommentedMap({"id": _unused(page, kind), "type": kind})
    element.update({k: _flow(v) for k, v in keys.items()})
    page["elements"].append(element)
    return _written(yaml, page)


def _unused(page: Any, name: str) -> str:
    taken = {element.get("id") for element in page["elements"]}
    return next(i for n in count(1) if (i := f"{name}_{n}") not in taken)


def _copy(node: Any) -> Any:
    """``node`` in the same style without its comments, which may belong to what
    follows it."""
    if not isinstance(node, dict | list):
        return node
    copy: Any = CommentedMap() if isinstance(node, dict) else CommentedSeq()
    if node.fa.flow_style():  # type: ignore[union-attr]
        copy.fa.set_flow_style()
    if isinstance(node, dict):
        copy.update({k: _copy(v) for k, v in node.items()})
    else:
        copy.extend(_copy(v) for v in node)
    return copy


def duplicate(text: str, element_id: str) -> str:
    """``text`` with a copy of an element at the end, a little down and to the right."""
    yaml = _yaml()
    page = yaml.load(text)
    copy = _copy(next(e for e in page["elements"] if e["id"] == element_id))
    copy["id"] = _unused(page, re.sub(r"_\d+$", "", element_id))
    for path in _coordinates(copy):
        point = copy
        for part in path:
            point = point[part]
        point[:] = [n + COPY_OFFSET for n in point]
    page["elements"].append(copy)
    return _written(yaml, page)


def remove(text: str, element_id: str) -> tuple[str, list[str]]:
    """``text`` without an element, the lines that end on it and its place in an
    enclosure (with the enclosure, if nothing is left in it); and the ids removed.
    Comments around them stay: they may be about something else."""
    yaml = _yaml()
    page = yaml.load(text)
    gone = {element_id}
    for element in page["elements"]:
        members: Any = element.get("contains") or []
        ends = [e for k in ("from", "to") if isinstance(e := element.get(k), str)]
        if element["type"] == "line" and any(
            element_id in (end, end.rpartition(".")[0]) for end in ends
        ):
            gone.add(element["id"])
        elif element_id in members:
            members.remove(element_id)
            if not members:
                gone.add(element["id"])
            text = _written(yaml, page)
    # As text, since deleting an element as YAML would take the comments below it along.
    elements = _yaml().load(text)["elements"]
    lines = text.splitlines(keepends=True)
    dash = elements.lc.col
    for i in reversed(range(len(elements))):
        if elements[i]["id"] not in gone:
            continue
        start = end = elements.lc.item(i)[0]
        for n in range(start + 1, len(lines)):
            content = lines[n].lstrip()
            if content and not content.startswith("#"):
                if len(lines[n]) - len(content) <= dash:
                    break
                end = n
        del lines[start : end + 1]
    text = "".join(lines)
    if len(gone) == len(elements):
        text = re.sub(r"^elements:", "elements: []", text, flags=re.MULTILINE)
    return text, sorted(gone)


def _alternatives(node: Any) -> Iterator[dict[str, Any]]:
    """The schemas a value can have, alone or as an item of a list."""
    for option in (*node.get("anyOf", ()), *node.get("oneOf", ()), node.get("items")):
        if option:
            yield from _alternatives(option)
    yield node


def _schema_names() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """By key: the keys that can go under it, and its fixed values. ``key.*`` has those
    of the names under a key that takes any name, such as ``bind``."""
    keys: defaultdict[str, set[str]] = defaultdict(set)
    values: defaultdict[str, set[str]] = defaultdict(set)
    for model in _MODELS:
        root = model.model_json_schema()
        parts = root.get("$defs", {})
        for part in (root, *parts.values()):
            for key, node in part.get("properties", {}).items():
                for option in _alternatives(node):
                    named = option.get("additionalProperties")
                    under = [(key, option)]
                    if isinstance(named, dict):
                        under += [(f"{key}.*", o) for o in _alternatives(named)]
                    for name, schema_ in under:
                        target = parts.get(schema_.get("$ref", "").rpartition("/")[2], schema_)
                        keys[name] |= target.get("properties", {}).keys()
                        values[name] |= {v for v in target.get("enum", ()) if isinstance(v, str)}
    return keys, values


def _params(spec: SymbolSpec) -> Iterator[str]:
    """The params a symbol type has a default for, without those it works out itself."""
    for key, value in spec.params({}).items():
        try:
            spec.params({key: value})
        except ValueError as exc:
            if "unknown parameter" in str(exc):
                continue  # not its own; else its value is only written otherwise
        yield key


def element_types(defs: Defs) -> list[str]:
    """Every type of element that can be added by itself: not ``line`` or ``enclosure``,
    which need others."""
    return sorted({*_TEMPLATES, "tile", *REGISTRY, *defs.glyphs})


def vocabulary(defs: Defs, alerts: Alerts) -> dict[str, Any]:
    """What a page's YAML can say, for completion: the keys, channels and params of each
    type of element, and by key, the ``keys`` under it and the ``values`` it takes."""
    keys, values = _schema_names()
    properties = {m: m.model_json_schema()["properties"].keys() for m in _MODELS}
    types: dict[str, dict[str, Iterable[str]]] = {
        kind: {
            "keys": properties[_MODEL_OF.get(kind, schema.SymbolModel)],
            "channels": LINE_CHANNELS if kind == "line" else (),
            "params": (),
        }
        for kind in (*element_types(defs), "line", "enclosure")
    }
    for kind in (*REGISTRY, *defs.glyphs):
        spec = glyph_spec(defs.glyphs[kind]) if kind in defs.glyphs else REGISTRY[kind]
        types[kind] |= {"channels": spec.channels, "params": _params(spec)}
    named: dict[str, Iterable[str]] = {
        **values,
        "type": types,
        "anchor": anchor_names(),
        "format": FORMATS,
        "thresholds": defs.thresholds,
        "map": defs.maps,
        "alerts": alerts.by_id(),
        **dict.fromkeys(("system", "systems", "annunciator"), tuple(alerts.systems)),
        **dict.fromkeys(("caution", "warning", "any", "when", "while"), tuple(defs.conditions)),
    }
    return {
        "types": {kind: {k: sorted(v) for k, v in names.items()} for kind, names in types.items()},
        "page": sorted(properties[schema.PageModel]),
        "keys": {key: sorted(names) for key, names in keys.items() if names},
        "values": {key: found for key, names in named.items() if (found := sorted(names))},
    }
