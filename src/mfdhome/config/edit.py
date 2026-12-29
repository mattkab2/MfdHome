"""Changing a page's YAML text for the config builder, keeping its comments."""

from __future__ import annotations

import io
from collections.abc import Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from itertools import count
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from mfdhome.config import schema
from mfdhome.config.build import Alerts, Defs
from mfdhome.layout.anchors import anchor_names
from mfdhome.symbols.format import FORMATS
from mfdhome.symbols.registry import REGISTRY, SymbolSpec, glyph_spec

type YamlPath = tuple[str | int, ...]

#: What a new symbol's channels are bound to, until someone picks an entity.
TODO_ENTITY = "sensor.todo"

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

#: The schema of a page and of each type of element.
_MODELS = (
    schema.PageModel,
    schema.SymbolModel,
    schema.LineModel,
    schema.TextModel,
    schema.NodeModel,
    schema.TileModel,
    schema.RoomModel,
    schema.WallModel,
    schema.LogModel,
    schema.AlertPanelModel,
    schema.GroupModel,
    schema.EnclosureModel,
)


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


def outline(text: str) -> tuple[dict[str, int], list[Handle]]:
    """The line each top-level element of a valid page starts on (from 1), and every
    coordinate they hold."""
    elements: Any = _yaml().load(text).get("elements") or []
    lines, handles = {}, []
    for i, element in enumerate(elements):
        lines[str(element["id"])] = elements.lc.item(i)[0] + 1
        for path in _coordinates(element):
            value = element
            for part in path:
                value = value[part]
            at = (float(value[0]), float(value[1]))
            handles.append(Handle(str(element["id"]), ("elements", i, *path), at))
    return lines, handles


def move(text: str, path: Sequence[str | int], to: tuple[float, float]) -> str:
    """``text`` with the coordinate at ``path`` set to ``to``. The YAML is written
    again in the file's own list indentation: comments stay, and an element in
    ``{...}`` over several lines is joined into one."""
    yaml = _yaml()
    page = yaml.load(text)
    point = page
    for part in path:
        point = point[part]
    point[:] = [int(n) if n == int(n) else n for n in to]
    return _written(yaml, page)


def _written(yaml: YAML, page: Any) -> str:
    dash = page["elements"].lc.col
    dash = 2 if dash is None else dash  # a list made here
    yaml.indent(mapping=2, sequence=dash + 2, offset=dash)
    out = io.StringIO()
    yaml.dump(page, out)
    return out.getvalue()


def _flow(value: Any) -> Any:
    """``value`` written as ``{...}`` and ``[...]``."""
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
    taken = {element.get("id") for element in page["elements"]}
    new = next(i for n in count(1) if (i := f"{kind}_{n}") not in taken)
    element = CommentedMap({"id": new, "type": kind})
    element.update({k: _flow(v) for k, v in keys.items()})
    page["elements"].append(element)
    return _written(yaml, page)


def _schema_words(node: Any) -> Iterator[str]:
    """The keys and fixed values in a JSON schema."""
    if isinstance(node, dict):
        yield from node.get("properties", ())
        yield from (v for v in (*node.get("enum", ()), node.get("const")) if isinstance(v, str))
        for value in node.values():
            yield from _schema_words(value)
    elif isinstance(node, list):
        for value in node:
            yield from _schema_words(value)


def _params(spec: SymbolSpec) -> Iterator[str]:
    """The params a symbol type has a default for, without those it works out itself."""
    for key, value in spec.params({}).items():
        with suppress(ValueError):
            spec.params({key: value})
            yield key


def element_types(defs: Defs) -> list[str]:
    """Every type of element that can be added by itself: not ``line`` or ``enclosure``,
    which need others."""
    return sorted({*_TEMPLATES, "tile", *REGISTRY, *defs.glyphs})


def words(defs: Defs, alerts: Alerts) -> set[str]:
    """What a page's YAML can name: types, channels, params, keys, fixed values and
    the house's own definitions."""
    specs = [*REGISTRY.values(), *map(glyph_spec, defs.glyphs.values())]
    return {
        *element_types(defs),
        *(word for model in _MODELS for word in _schema_words(model.model_json_schema())),
        *(word for spec in specs for word in (*spec.channels, *_params(spec))),
        *anchor_names(),
        *FORMATS,
        *defs.thresholds,
        *defs.maps,
        *defs.conditions,
        *defs.placeholders,
        *alerts.systems,
        *alerts.by_id(),
    }
