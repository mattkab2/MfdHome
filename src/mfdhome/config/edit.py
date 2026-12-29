"""Changing a page's YAML text for the config builder, keeping its comments."""

from __future__ import annotations

import io
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from ruamel.yaml import YAML

type YamlPath = tuple[str | int, ...]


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
    dash = page["elements"].lc.col
    yaml.indent(mapping=2, sequence=dash + 2, offset=dash)
    out = io.StringIO()
    yaml.dump(page, out)
    return out.getvalue()
