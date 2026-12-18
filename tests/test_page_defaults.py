"""0.16 page format: id from the file name, a drawn title, defaults, removed keys."""

import textwrap
from pathlib import Path

import pytest

from mfdhome.config import ConfigError, load_page
from mfdhome.model import GroupElement, LineElement, Readout, SymbolElement, snapshot_from_ha_states
from mfdhome.render.page import render_page
from mfdhome.themes import LCD, Target

TABLET = Target("tablet", 1280, 768)


def page(tmp_path: Path, body: str, name: str = "power.yaml") -> Path:
    path = tmp_path / name
    path.write_text(textwrap.dedent(body))
    return path


def errors(path: Path) -> list[str]:
    with pytest.raises(ConfigError) as info:
        load_page(path)
    return [f"{i.loc}: {i.message}" if i.loc else i.message for i in info.value.issues]


def test_id_title_and_canvas(tmp_path: Path) -> None:
    loaded = load_page(page(tmp_path, "title: POWER\n"))
    assert (loaded.id, loaded.title, loaded.width, loaded.height) == ("power", "POWER", 1000, 600)
    svg = render_page(loaded, snapshot_from_ha_states([]), LCD, TABLET)
    assert '<g id="title"><text x="80" y="40" text-anchor="middle"' in svg and ">POWER<" in svg


def test_readout_defaults(tmp_path: Path) -> None:
    loaded = load_page(
        page(
            tmp_path,
            """\
            title: P
            elements:
              - {id: l, type: line, from: [0, 0], to: [9, 0], bind: {rate: sensor.r},
                 readouts: [rate, {value: rate, abs: false}]}
              - {id: b, type: battery, at: [50, 50], bind: {level: sensor.soc, power: sensor.p},
                 readouts: [power]}
            """,
        )
    )
    line, battery = loaded.elements
    assert isinstance(line, LineElement) and isinstance(battery, SymbolElement)
    assert line.readouts == (Readout("rate", "auto", True), Readout("rate", "auto", False))
    assert battery.readouts == (Readout("power", "auto", False),)


def test_group_grid_and_padding(tmp_path: Path) -> None:
    loaded = load_page(
        page(
            tmp_path,
            """\
            title: P
            elements:
              - {id: g, type: group, at: [0, 0], grid: {columns: 2, gap: 4}, padding: 0,
                 items: [{id: a, type: gauge, bind: {value: sensor.a}},
                         {id: b, type: gauge, bind: {value: sensor.b}}]}
            """,
        )
    )
    [group] = loaded.elements
    assert isinstance(group, GroupElement)
    left, right = (item.at for item in group.items)
    assert left[1] == right[1] and right[0] > left[0]


@pytest.mark.parametrize(
    ("body", "name", "expected"),
    [
        ("page: power\ntitle: P\n", "power.yaml", "the page id is the file name: drop 'page:'"),
        ("title: P\n", "my page.yaml", "the file name 'my page' is the page id"),
        (
            "title: P\nelements:\n  - {id: title, type: text, at: [80, 40], text: P}\n",
            "power.yaml",
            "elements[0].id: the page draws its 'title:' now: drop this element",
        ),
        (
            "title: P\nelements:\n  - {id: g, type: group, at: [0, 0],"
            " layout: {grid: {columns: 1}}, items: [{id: a, type: gauge}]}\n",
            "power.yaml",
            "'layout: {grid: {...}}' is now 'grid: {columns, gap}'",
        ),
        (
            "title: P\nelements:\n  - {id: l, type: line, from: [0, 0], to: [1, 0],"
            " bind: {rate: sensor.r}, readouts: [{value: rate, unit: W}]}\n",
            "power.yaml",
            "readouts[0].unit: unknown key 'unit'",
        ),
        (
            "title: P\nelements:\n  - {id: t, type: gauge, at: [0, 0], params: {unit: kPa},"
            " bind: {value: sensor.p}}\n",
            "power.yaml",
            "'unit' goes on the binding",
        ),
        (
            "title: P\nelements:\n  - {id: t, type: gauge, at: [0, 0], bind: {value: sensor.p},"
            " name: {text: T, anchor: top-center}}\n",
            "power.yaml",
            "name.anchor: 'top-center' is now 'top'",
        ),
    ],
)
def test_old_forms_name_the_new(tmp_path: Path, body: str, name: str, expected: str) -> None:
    msgs = errors(page(tmp_path, body, name))
    assert any(expected in m for m in msgs), msgs
