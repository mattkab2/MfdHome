"""Load errors in plain words: pydantic's messages translated, with suggestions.

``unknown`` words every "unknown <kind>" message the loader gives, adding the
closest known name. ``translate`` turns one pydantic error into a message that
names the fix, using the model to find the keys allowed where a key is unknown.
"""

from __future__ import annotations

import re
import types
from collections.abc import Iterable, Iterator
from difflib import get_close_matches
from typing import Annotated, Any, Union, get_args, get_origin

from pydantic import BaseModel
from pydantic_core import ErrorDetails

from mfdhome.config.errors import Loc, is_union_tag

#: List the choices in a message only when there are at most this many.
_LISTED = 12


def unknown(
    kind: str, name: str, choices: Iterable[str], *, otherwise: str = "", listed: bool = True
) -> str:
    """``unknown <kind> 'name'``, with the closest choice, or the choices if few.

    ``otherwise`` is added when there is neither a close choice nor a short list
    (``listed=False``: never a list).
    """
    options = list(dict.fromkeys(choices))
    message = f"unknown {kind} {name!r}"
    close = get_close_matches(name, options, n=1, cutoff=0.7)
    if close:
        return f"{message} (did you mean {close[0]!r}?)"
    if listed and options and len(options) <= _LISTED:
        return f"{message}; expected: {', '.join(options)}"
    return f"{message}; {otherwise}" if otherwise else message


#: What a tuple field holds, by key.
_SHAPES = {
    "at": "[x, y]",
    "label_at": "[x, y]",
    "via": "[x, y]",
    "points": "[x, y]",
    "from": "[x, y]",
    "to": "[x, y]",
    "ports": "[x, y]",
    "offset": "[dx, dy]",
    "between": "[low, high]",
    "size": "[width, height]",
    "gap": "[x, y], or one number for both",
    "rect": "[x, y, width, height]",
    "circle": "[cx, cy, r]",
    "line": "[x1, y1, x2, y2]",
}

#: What a pattern-checked string holds, by pattern.
_PATTERNS = {
    r"^[a-z_]+\.[a-z0-9_]+$": "an entity id such as sensor.grid_power",
    r"^[A-Za-z_][A-Za-z0-9_.&-]*$": (
        "an id: letters, digits, '_', '.', '-' or '&', starting with a letter or '_'"
    ),
    r"^[A-Za-z_][A-Za-z0-9_.-]*$": (
        "a display id: letters, digits, '_', '.' or '-', starting with a letter or '_'"
    ),
    r"^[a-z_][a-z0-9_]*$": "a lowercase name: letters, digits and '_'",
    r"^[MmLlHhVvCcSsQqTtAaZz0-9eE.,\s+-]+$": (
        "SVG path data: commands (M, L, C, Z, ...) and numbers"
    ),
}

_TYPES = {
    "float_parsing": "a number",
    "float_type": "a number",
    "int_parsing": "a whole number",
    "int_type": "a whole number",
    "int_from_float": "a whole number",
    "bool_parsing": "true or false",
    "bool_type": "true or false",
    "string_type": "text",
    "list_type": "a list, such as [a, b]",
    "dict_type": "a mapping, such as {key: value}",
    "model_type": "a mapping, such as {key: value}",
    "model_attributes_type": "a mapping, such as {key: value}",
    "time_delta_parsing": "a duration such as 30s, 15m, 1h or 7d",
    "time_delta_type": "a duration such as 30s, 15m, 1h or 7d",
}

_BOUNDS = {
    "greater_than": ("gt", "more than"),
    "greater_than_equal": ("ge", "at least"),
    "less_than": ("lt", "less than"),
    "less_than_equal": ("le", "at most"),
}


def _key(loc: Loc) -> str | None:
    """The last key in ``loc`` that appears in the YAML."""
    return next((p for p in reversed(loc) if isinstance(p, str) and not is_union_tag(p)), None)


def _shape(loc: Loc) -> str:
    key = _key(loc)
    return _SHAPES.get(key, "a list") if key is not None else "a list"


def _models(tp: Any) -> Iterator[type[BaseModel]]:
    """The models ``tp`` may be directly (through Annotated, unions and None)."""
    if get_origin(tp) is Annotated:
        yield from _models(get_args(tp)[0])
    elif get_origin(tp) in (Union, types.UnionType):
        for arg in get_args(tp):
            yield from _models(arg)
    elif isinstance(tp, type) and issubclass(tp, BaseModel):
        yield tp


def _items(tp: Any) -> Any:
    """The item type of a list, tuple or dict value type inside ``tp``, if any."""
    if get_origin(tp) is Annotated or get_origin(tp) in (Union, types.UnionType):
        for arg in get_args(tp):
            inner = _items(arg)
            if inner is not None:
                return inner
        return None
    if get_origin(tp) in (list, tuple):
        return get_args(tp)[0]
    if get_origin(tp) is dict:
        return get_args(tp)[1]
    return None


def _field(model: type[BaseModel], key: str) -> Any:
    for name, info in model.model_fields.items():
        if key in (name, info.alias):
            return info.annotation
    return None


def keys_at(model: type[BaseModel], loc: Loc) -> list[str]:
    """The keys allowed at ``loc`` (a path into data validated as ``model``)."""
    tp: Any = model
    for part in loc:
        models = list(_models(tp))
        if isinstance(part, str) and is_union_tag(part):
            name = re.search(r"(\w+Model)\]?$", part)
            if name is not None:
                tp = next((m for m in models if m.__name__ == name.group(1)), tp)
            continue
        if isinstance(part, str) and len(models) == 1:
            found = _field(models[0], part)
            tp = found if found is not None else _items(tp)
        else:
            tp = _items(tp)
        if tp is None:
            return []
    models = list(_models(tp))
    if len(models) != 1:
        return []
    return [info.alias or name for name, info in models[0].model_fields.items()]


def _literal(err: ErrorDetails) -> str:
    choices = re.findall(r"'([^']*)'", str(err.get("ctx", {}).get("expected", "")))
    value = err.get("input")
    listed = ", ".join(choices)
    if isinstance(value, str):
        return f"{unknown('value', value, choices, listed=False)}; expected: {listed}"
    return f"expected one of: {listed}"


def translate(err: ErrorDetails, model: type[BaseModel]) -> str:
    """One pydantic error as a message that names the fix."""
    kind, loc, ctx = err["type"], tuple(err["loc"]), err.get("ctx", {})
    message = str(err["msg"])
    match kind:
        case "extra_forbidden":
            return unknown("key", str(loc[-1]), keys_at(model, loc[:-1]))
        case "missing":
            return "required, but missing"
        case "literal_error":
            return _literal(err)
        case "value_error":
            return message.removeprefix("Value error, ")
        case "assertion_error":
            return message.removeprefix("Assertion failed, ")
        case "tuple_type":
            return f"expected {_shape(loc)}"
        case "too_short" | "too_long" if ctx.get("field_type") == "Tuple":
            return f"expected {_shape(loc)}"
        case "too_short":
            n = ctx.get("min_length", 1)
            return f"needs at least {n} item{'s' if n != 1 else ''}"
        case "too_long":
            return f"takes at most {ctx.get('max_length')} items"
        case "string_too_short":
            n = ctx.get("min_length", 1)
            return "must not be empty" if n == 1 else f"needs at least {n} characters"
        case "string_too_long":
            return f"at most {ctx.get('max_length')} characters"
        case "string_pattern_mismatch":
            what = _PATTERNS.get(str(ctx.get("pattern")))
            return f"expected {what}" if what else "not allowed here: check the characters"
        case _ if kind in _BOUNDS:
            key, words = _BOUNDS[kind]
            bound = ctx.get(key)
            return (
                f"must be {words} {bound:g}"
                if isinstance(bound, float)
                else f"must be {words} {bound}"
            )
        case _ if kind in _TYPES:
            return f"expected {_TYPES[kind]}"
    return message


def join(messages: list[str]) -> str:
    """Messages for one place (union branches) as one: ``expected a or b``."""
    unique = list(dict.fromkeys(messages))
    expected = [m.removeprefix("expected ") for m in unique if m.startswith("expected ")]
    others = [m for m in unique if not m.startswith("expected ")]
    parts = [f"expected {' or '.join(expected)}"] if expected else []
    return "; ".join(parts + others)
