"""The config builder: drawing a page's text, its errors, and saving it."""

import re
import shutil
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient

import mfdhome.cli as cli
from mfdhome.config.edit import add, change, element_types, remove, template
from mfdhome.config.load import load_page, load_shared
from mfdhome.server.editor import create_editor
from mfdhome.sources.fixture import load_fixture
from tests.support import CONFIG, FIXTURES

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
type ClientFactory = Callable[[web.Application], Awaitable[TestClient[Any, Any]]]


@pytest.fixture
async def client(tmp_path: Path, aiohttp_client: ClientFactory) -> TestClient[Any, Any]:
    shutil.copytree(CONFIG, tmp_path / "config")
    states = load_fixture(FIXTURES / "electrical_normal.json")
    return await aiohttp_client(create_editor(tmp_path / "config", states, T0))


async def test_every_page_draws(client: TestClient[Any, Any]) -> None:
    assert "mfdhome edit" in await (await client.get("/")).text()
    pages = await (await client.get("/pages")).json()
    assert set(pages) == {path.stem for path in (CONFIG / "pages").glob("*.yaml")}
    for page, text in pages.items():
        answer = await (await client.post("/render", json={"page": page, "text": text})).json()
        assert answer["issues"] == []
        assert f'data-page="{page}"' in answer["svg"]


async def test_errors_have_their_line(client: TestClient[Any, Any]) -> None:
    text = "title: P\nelements:\n  - {id: b, type: battery, at: [100, 100]}\n"
    answer = await (await client.post("/render", json={"page": "p", "text": text})).json()
    [issue] = answer["issues"]
    assert issue["line"] == 3 and "'level' is not bound" in issue["text"]
    answer = await (await client.post("/render", json={"page": "p", "text": "title: ["})).json()
    assert answer["issues"] and "svg" not in answer


async def test_shared_files_are_read_again(client: TestClient[Any, Any], tmp_path: Path) -> None:
    (tmp_path / "config" / "defs.yaml").write_text("nope: 1\n")
    message = {"page": "p", "text": "title: P\n"}
    [issue] = (await (await client.post("/render", json=message)).json())["issues"]
    assert issue["line"] is None and "defs.yaml:1" in issue["text"]  # not a line of the page


async def test_save(client: TestClient[Any, Any], tmp_path: Path) -> None:
    path = tmp_path / "config" / "pages" / "new.yaml"
    first, second = "title: A  # kept as typed\n", "title: B\n"

    async def save(text: str, base: str | None, page: str = "new") -> int:
        message = {"page": page, "text": text, "base": base}
        return (await client.post("/save", json=message)).status

    assert await save("title: [\n", None) == 409  # errors
    assert not path.exists()
    assert await save(first, None) == 204
    assert path.read_text() == first
    assert await save(second, None) == 409  # exists now
    assert await save(second, first) == 204
    assert await save(first, first) == 409  # changed on disk since
    assert path.read_text() == second
    assert await save(first, None, "../defs") == 400


async def test_only_json_is_accepted(client: TestClient[Any, Any]) -> None:
    """A form or script on another site can't write pages."""
    message = '{"page": "p", "text": "title: P", "base": null}'
    response = await client.post("/save", data=message, headers={"Content-Type": "text/plain"})
    assert response.status == 415


def test_edit_without_home_assistant(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ran: list[dict[str, Any]] = []
    monkeypatch.chdir(tmp_path)  # no .env
    for name in ("HA_URL", "HA_TOKEN", "SUPERVISOR_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli.web, "run_app", lambda _app, **options: ran.append(options))
    assert cli.main(["edit", str(CONFIG)]) == 0
    assert ran[0]["host"] == "127.0.0.1"


PAGE = """\
title: P
elements:
  # a comment
  - id: bus
    type: node
    at: [100, 100]       # beside it
  - {id: feed, type: line, from: [40, 100], to: bus, via: [[60, 50.5]]}
"""


async def test_a_drawing_names_what_can_be_dragged(client: TestClient[Any, Any]) -> None:
    answer = await (await client.post("/render", json={"page": "p", "text": PAGE})).json()
    bus, feed = answer["elements"]
    assert bus == {"id": "bus", "line": 4, "ends": [None, None], "route": None}
    assert feed["line"] == 7 and feed["ends"] == [None, "bus"]
    assert feed["route"] == [[40, 100], [60, 50.5], [100, 100]]
    assert {(h["element"], *h["path"][2:]): h["at"] for h in answer["handles"]} == {
        ("bus", "at"): [100, 100],
        ("feed", "from"): [40, 100],
        ("feed", "via", 0): [60, 50.5],
    }


async def test_move(client: TestClient[Any, Any]) -> None:
    async def moved(path: list[str | int], to: list[float]) -> str:
        message = {"page": "p", "text": PAGE, "changes": [{"path": path, "value": to}]}
        text: str = (await (await client.post("/change", json=message)).json())["text"]
        return text

    assert await moved(["elements", 0, "at"], [90, 110]) == PAGE.replace(
        "[100, 100]       #", "[90, 110]        #"
    )
    assert await moved(["elements", 1, "via", 0], [60, 40]) == PAGE.replace("50.5", "40")


def test_move_keeps_the_indentation_of_lists() -> None:
    flush = "title: P\nelements:\n- id: bus\n  type: node\n  at: [1, 2]\n"
    assert change(flush, [(["elements", 0, "at"], [3, 4])]) == flush.replace("[1, 2]", "[3, 4]")


def test_bends_come_and_go() -> None:
    """Without touching the comments around them, which YAML ties to the key before."""
    straight = """\
title: P
elements:
  - id: a
    from: x   # from x
    to: y

  # --- the next section
  - {id: b, from: x, to: y}   # beside it
"""
    bends = [[1, 2.5], [3, 4]]
    paths = [["elements", i, "via"] for i in (0, 1)]
    bent = change(straight, [(path, bends) for path in paths])
    assert "    via: [[1, 2.5], [3, 4]]\n    to: y\n\n  # --- the next" in bent
    assert "{id: b, from: x, via: [[1, 2.5], [3, 4]], to: y}" in bent
    back = change(bent, [(path, []) for path in paths])
    assert re.sub(" +#", " #", back) == re.sub(" +#", " #", straight)
    last = (
        "elements:\n  - id: a\n    to: y\n    via: [[1, 2]]   # note\n\n  # --- next\n  - id: b\n"
    )
    assert change(last, [(paths[0], [])]) == last.replace("    via: [[1, 2]]   # note\n", "")


def test_every_type_can_be_added() -> None:
    """Each loads as it is added."""
    defs, alerts = load_shared(CONFIG)
    types = element_types(defs)
    assert {"battery", "group", "tile", "wall", *defs.glyphs} <= set(types)
    for kind in types:
        text = add("title: P\nelements: []\n", kind, template(kind, defs, alerts))
        page = load_page("p.yaml", defs, alerts, text)
        assert [e.id for e in page.elements] == [f"{kind}_1"]


async def test_add(client: TestClient[Any, Any]) -> None:
    """At the end of the page, one key per line, with an unused id."""
    text = PAGE + "  - {id: battery_1, type: node, at: [1, 2]}\n"
    message = {"page": "p", "text": text, "type": "battery"}
    added = (await (await client.post("/add", json=message)).json())["text"]
    assert added == text + (
        "  - id: battery_2\n    type: battery\n    at: [500, 300]\n    bind: {level: sensor.todo}\n"
    )


async def test_connect(client: TestClient[Any, Any]) -> None:
    text = PAGE + "  - {id: main, type: breaker, at: [300, 100], bind: {state: switch.a}}\n"
    answer = await (await client.post("/render", json={"page": "p", "text": text})).json()
    ports = answer["ports"]
    assert ports["bus"] == [100, 100] and ports["main.in"] == [280, 100]
    assert "main.left" not in ports and "main.top" in ports  # 'in' is the left edge
    message = {"page": "p", "text": text, "ends": ["bus", "main.in"]}
    joined = (await (await client.post("/add", json=message)).json())["text"]
    assert joined == text + "  - id: line_1\n    type: line\n    from: bus\n    to: main.in\n"


async def test_words(client: TestClient[Any, Any]) -> None:
    words = await (await client.get("/words")).json()
    assert words["entities"]["sensor.grid_power"].endswith(" W")
    assert set(words["add"]) | {"line", "enclosure"} == set(words["types"])
    battery, line = words["types"]["battery"], words["types"]["line"]
    assert battery["channels"] == ["level", "power"] and "orientation" in battery["keys"]
    assert "via" in line["keys"] and line["channels"] == ["rate", "rate_back", "state"]
    assert "swing" in words["types"]["opening"]["params"]
    assert "cabinet" not in words["types"]["furnace"]["params"]  # worked out by the symbol
    assert "threshold" in words["keys"]["flow"] and "scale" in words["keys"]["bind.*"]
    assert words["values"]["draw"] == ["cased", "plain", "wavy"]
    assert "caution" in words["values"]["map.*"] and "annunciator" in words["page"]


CABINET = """\
title: P
elements:
  # the bus
  - id: bus
    type: node
    at: [100, 100]   # beside it

  # --- equipment
  - {id: main_1, type: breaker, at: [300, 100], bind: {state: switch.a}}   # main
  - id: box
    type: enclosure
    contains: [main_1]
    # inside the box
    name: BOX

  # --- lines
  - {id: feed, type: line, from: bus, to: main_1.in}

  # --- the rest
  - {id: hall, type: room, points: [[1, 2], [3, 4], [5, 6]], label_at: [3, 3]}
"""


async def test_delete(client: TestClient[Any, Any]) -> None:
    """With the lines on it and an enclosure it leaves empty, but no comment around."""
    message = {"page": "p", "text": CABINET, "id": "main_1"}
    answer = await (await client.post("/delete", json=message)).json()
    assert answer["gone"] == ["box", "feed", "main_1"]
    assert answer["text"] == (
        "title: P\nelements:\n  # the bus\n  - id: bus\n    type: node\n"
        "    at: [100, 100]   # beside it\n\n  # --- equipment\n\n  # --- lines\n\n"
        "  # --- the rest\n"
        "  - {id: hall, type: room, points: [[1, 2], [3, 4], [5, 6]], label_at: [3, 3]}\n"
    )
    left = answer["text"]
    for last in ("bus", "hall"):
        left, _gone = remove(left, last)
    assert load_page("p.yaml", text=left).elements == ()
    assert "- id: node_1" in add(left, "node", {"at": [1, 2]})


def test_delete_keeps_an_enclosure_with_others_in_it() -> None:
    text = CABINET.replace("[main_1]", "[main_1, bus]")
    left, gone = remove(text, "main_1")
    assert gone == ["feed", "main_1"] and "contains: [bus]" in left


async def test_duplicate(client: TestClient[Any, Any]) -> None:
    async def duplicated(name: str) -> str:
        message = {"page": "p", "text": CABINET, "id": name}
        text: str = (await (await client.post("/duplicate", json=message)).json())["text"]
        assert text.startswith(CABINET)
        return text.removeprefix(CABINET)

    assert await duplicated("bus") == "  - id: bus_1\n    type: node\n    at: [120, 120]\n"
    assert await duplicated("main_1") == (
        "  - {id: main_2, type: breaker, at: [320, 120], bind: {state: switch.a}}\n"
    )
    assert "[[21, 22], [23, 24], [25, 26]], label_at: [23, 23]" in await duplicated("hall")
