"""Load errors name the fix: plain words, suggestions, no pydantic wording."""

import textwrap
from pathlib import Path

import pytest

from mfdhome.config import ConfigError, load_alerts, load_defs, load_page
from mfdhome.config.load import load_displays
from mfdhome.config.messages import unknown

#: pydantic's own wording, which never reaches a user.
PYDANTIC = (
    "Input should",
    "Extra inputs",
    "Field required",
    "Value error",
    "String should",
    "List should",
    "Tuple should",
    "Dictionary should",
    "Assertion failed",
)

PAGE = """\
title: P
canvas: {width: 1000, height: 600}
elements:
"""


def messages(tmp_path: Path, kind: str, body: str) -> list[str]:
    path = tmp_path / f"{kind}.yaml"
    path.write_text(textwrap.dedent(body))
    load = {"page": load_page, "alerts": load_alerts, "defs": load_defs}
    with pytest.raises(ConfigError) as info:
        if kind == "displays":
            load_displays(path, ["p"])
        else:
            load[kind](path)
    return [f"{i.loc}: {i.message}" for i in info.value.issues]


def page(*elements: str) -> str:
    return PAGE + "".join(f"  - {e}\n" for e in elements)


#: Broken configs across every file, each giving at least one message.
BROKEN = [
    ("page", page("{id: a, type: battery, at: [0, 0], flwo: 1}")),
    ("page", page("{id: a, type: battery, at: 5}")),
    ("page", page("{id: a, type: battery, at: [0, 0, 0]}")),
    ("page", page("{id: a, type: battery}")),
    ("page", page("{id: a b, type: text, at: [0, 0], text: x}")),
    ("page", page("{id: a, type: line, from: 5, to: [1, 1]}")),
    ("page", page("{id: a, type: line, from: [0, 0], to: [1, 1], tag: TOOLONG}")),
    ("page", page("{id: a, type: line, from: [0, 0], to: [1, 1], draw: dashed}")),
    ("page", page("{id: a, type: battery, at: [0, 0], status: {thresholds: 5}}")),
    ("page", page("{id: a, type: battery, at: [0, 0], bind: {level: Sensor.X}}")),
    ("page", page("{id: a, type: battery, at: [0, 0], status: {caution: {any: 5}}}")),
    ("page", page("{id: a, type: room, points: [[0, 0], [1, 1]]}")),
    ("page", page("{id: a, type: alert_log, at: [0, 0], size: [0, 10]}")),
    ("page", page("{id: a, type: line, from: [0, 0], to: [1, 1], flow: {threshold: -1}}")),
    ("page", "title: P\ncanvas: {width: wide, height: 600}\n"),
    ("alerts", "alerts:\n  - {id: a, system: S, message: M, severity: advisry, when: []}\n"),
    ("alerts", "systems: [S]\nalerts:\n  - {id: a, system: S, message: M}\n"),
    ("alerts", "systems: [S]\nlog: [{entity: sensor.a, lable: A, system: S}]\n"),
    (
        "alerts",
        "systems: [S]\nalerts:\n"
        "  - {id: a, system: S, message: M, severity: caution, for: 30 sec,\n"
        "     when: [{entity: sensor.x, gt: abc}]}\n",
    ),
    ("defs", "stale_after: {default: soon}\n"),
    ("defs", "thresholds: {t: {caution_lo: 1}}\n"),
    ("defs", "glyphs: {g: {size: [40, 48], shapes: [{path: '<script>'}]}}\n"),
    ("defs", "glyphs: {g: {size: [0, 48], shapes: [{line: [0, 0, 4, 4]}]}}\n"),
    ("displays", "displays: {a: {theme: lcd, size: 1280x800, home: p}}\n"),
    ("displays", "displays: {a: {theme: lcd, size: [1280, 800], home: p, refresh: often}}\n"),
]


@pytest.mark.parametrize(("kind", "body"), BROKEN)
def test_no_pydantic_wording(tmp_path: Path, kind: str, body: str) -> None:
    msgs = messages(tmp_path, kind, body)
    assert msgs
    for m in msgs:
        assert not any(phrase in m for phrase in PYDANTIC), m


@pytest.mark.parametrize(
    ("kind", "body", "expected"),
    [
        (
            "page",
            page("{id: a, type: battery, at: [0, 0], flwo: 1}"),
            "elements[0].flwo: unknown key 'flwo'",
        ),
        (
            "page",
            page("{id: a, type: line, from: [0, 0], to: [1, 1], flwo: true}"),
            "elements[0].flwo: unknown key 'flwo' (did you mean 'flow'?)",
        ),
        ("page", page("{id: a, type: battery, at: 5}"), "elements[0].at: expected [x, y]"),
        ("page", page("{id: a, type: batery, at: [0, 0]}"), "(did you mean 'battery'?)"),
        ("page", page("{id: a, type: battery}"), "elements[0].at: required, but missing"),
        (
            "page",
            page("{id: a, type: line, from: 5, to: [1, 1]}"),
            "elements[0].from: expected [x, y] or text",
        ),
        (
            "page",
            page("{id: a, type: battery, at: [0, 0], bind: {level: Sensor.X}}"),
            "bind.level.entity: expected an entity id such as sensor.grid_power",
        ),
        (
            "page",
            page("{id: a, type: battery, at: [0, 0], status: {thresholds: 5}}"),
            "status.thresholds: expected text or a mapping, such as {key: value}",
        ),
        (
            "page",
            page("{id: a, type: line, from: [0, 0], to: [1, 1], draw: dashed}"),
            "elements[0].draw: unknown value 'dashed' (did you mean 'cased'?); "
            "expected: cased, plain, wavy",
        ),
        (
            "page",
            page("{id: a, type: room, points: [[0, 0], [1, 1]]}"),
            "elements[0].points: needs at least 3 items",
        ),
        (
            "page",
            page("{id: a, type: battery, at: [0, 0], name: {text: B, anchor: botom}}"),
            "unknown anchor 'botom' (did you mean 'bottom'?)",
        ),
        (
            "alerts",
            "alerts:\n  - {id: a, system: S, message: M, severity: advisry, when: []}\n",
            "alerts[0].severity: unknown value 'advisry' (did you mean 'advisory'?); "
            "expected: advisory, caution, warning",
        ),
        (
            "alerts",
            "systems: [S]\nlog: [{entity: sensor.a, lable: A, system: S}]\n",
            "log[0].lable: unknown key 'lable' (did you mean 'label'?)",
        ),
        (
            "alerts",
            "systems: {S: {label: S}}\n",
            "systems: 'systems' is a list now, and each plate reads its id",
        ),
        ("alerts", "systems: [S, S]\n", "systems[1]: system 'S' is listed twice"),
        (
            "defs",
            "averaging: {entities: {sensor.a: false}}\n",
            "'averaging: {entities: {...}}' is now 'average: {...}'",
        ),
        ("displays", "displays: {a: {theme: lcd, size: [10, 10]}}\n", "displays.a: give 'pages'"),
        (
            "displays",
            "displays: {a&b: {theme: lcd, size: [10, 10], home: p}}\n",
            "displays.a&b: expected a display id",
        ),
        (
            "alerts",
            "systems: [S]\nalerts:\n"
            "  - {id: a, system: S, message: M, severity: caution, for: 30 sec, when: []}\n",
            "alerts[0].for: expected a duration such as 30s, 15m, 1h or 7d",
        ),
        (
            "defs",
            "thresholds: {t: {caution_lo: 1}}\n",
            "unknown key 'caution_lo' (did you mean 'caution_low'?)",
        ),
        (
            "displays",
            "displays: {a: {theme: lcd, size: 1280x800, home: p}}\n",
            "displays.a.size: expected [width, height]",
        ),
        (
            "displays",
            "displays: {a: {theme: lcd, size: [0, 800], home: p}}\n",
            "displays.a.size[0]: must be more than 0",
        ),
        (
            "displays",
            "displays: {a: {theme: lcdd, size: [1280, 800], home: p}}\n",
            "unknown theme 'lcdd' (did you mean 'lcd'?)",
        ),
    ],
)
def test_message(tmp_path: Path, kind: str, body: str, expected: str) -> None:
    msgs = messages(tmp_path, kind, body)
    assert any(expected in m for m in msgs), msgs


class TestUnknown:
    def test_suggests_the_closest(self) -> None:
        assert (
            unknown("key", "colr", ["color", "size"])
            == "unknown key 'colr' (did you mean 'color'?)"
        )

    def test_lists_a_few_choices(self) -> None:
        assert unknown("page", "zzz", ["a", "b"]) == "unknown page 'zzz'; expected: a, b"

    def test_not_a_long_list(self) -> None:
        many = [f"choice{i}" for i in range(20)]
        assert unknown("type", "zzz", many, otherwise="see the docs") == (
            "unknown type 'zzz'; see the docs"
        )

    def test_a_far_name_gets_no_suggestion(self) -> None:
        assert unknown("key", "style", ["type", "id"], listed=False) == "unknown key 'style'"
