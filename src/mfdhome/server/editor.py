"""The config builder (``mfdhome edit``): a page's YAML beside a drawing of it.

The browser holds the text and sends it here to be checked and drawn, so the
server keeps no copy of a page being edited. Shared definitions and alerts are
read again for every drawing, so that edits to those files show at once.
Pages are written only by a save. Serve it on this machine only.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from aiohttp import web

from mfdhome.config import Alerts, Config, ConfigError, Defs
from mfdhome.config.edit import (
    add,
    change,
    duplicate,
    element_types,
    outline,
    remove,
    template,
    vocabulary,
)
from mfdhome.config.load import PAGE_ID, PAGES_DIR, load_page, load_shared
from mfdhome.layout.path import Point
from mfdhome.mfd.display import Display
from mfdhome.model.page import (
    Element,
    GroupElement,
    LineElement,
    NodeElement,
    Page,
    SymbolElement,
    TileElement,
)
from mfdhome.model.state import StateSnapshot
from mfdhome.server.runtime import Runtime
from mfdhome.symbols.geometry import find_port, port_names

EDITOR_HTML = files("mfdhome.server").joinpath("static/editor.html").read_text(encoding="utf-8")


def draw(
    directory: Path, path: Path, text: str, state: StateSnapshot, now: datetime
) -> tuple[Page, str]:
    """Page file ``path`` if it held ``text``, and its SVG on a color display of the
    page's own shape. Raises ``ConfigError`` when it doesn't load."""
    defs, alerts = load_shared(directory)
    page = load_page(path, defs, alerts, text)
    display = Display("editor", "lcd", round(page.width), round(page.height), page.id, (page.id,))
    runtime = Runtime(Config(defs, {page.id: page}, alerts, {display.id: display}))
    runtime.update(state, now)
    return page, runtime.render(display.id)


def _ends(element: Element) -> Iterator[tuple[str, Point]]:
    """Where a line can end on ``element``, as a line names it, without the corners."""
    if isinstance(element, NodeElement):
        yield element.id, element.at
    elif isinstance(element, SymbolElement | GroupElement | TileElement):
        seen = set()
        for port in port_names(element):  # its own first: 'in' rather than 'left'
            at = find_port(element, port).point
            if "-" not in port and at not in seen:
                seen.add(at)
                yield f"{element.id}.{port}", at


def drawing(page: Page, svg: str, text: str) -> dict[str, Any]:
    """What the browser needs to show ``page`` and drag what is on it: its elements'
    places in ``text`` (a line's with its route), every coordinate and port, and the
    names it defines."""
    elements, handles, names = outline(text)
    routes = {e.id: e.points for e in page.elements if isinstance(e, LineElement)}
    ports = {end: at for element in page.elements for end, at in _ends(element)}
    return {
        "svg": svg,
        "elements": [{**element, "route": routes.get(element["id"])} for element in elements],
        "handles": [asdict(handle) for handle in handles],
        "ports": ports,
        "names": names,
        "issues": [],
    }


def create_editor(directory: Path, state: StateSnapshot, now: datetime) -> web.Application:
    """The builder's web app for the config in ``directory``, drawing with ``state``
    as of ``now``."""
    pages = directory / PAGES_DIR

    async def body(request: web.Request) -> tuple[Path, dict[str, Any]]:
        """The page file and message of a request. Another site's page can't send
        JSON here without this server's consent, so nothing else is accepted."""
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType(text="send JSON")
        message = await request.json()
        if not PAGE_ID.fullmatch(message["page"]):
            raise web.HTTPBadRequest(
                text="a page's name has letters, digits, '_', '.' or '-', and starts "
                "with a letter or '_'"
            )
        return pages / f"{message['page']}.yaml", message

    def drawn(path: Path, text: str) -> dict[str, Any]:
        try:
            return drawing(*draw(directory, path, text, state, now), text)
        except ConfigError as exc:
            return {
                "issues": [
                    {"line": issue.line if issue.path == path else None, "text": str(issue)}
                    for issue in exc.issues
                ]
            }

    async def index(_request: web.Request) -> web.Response:
        return web.Response(text=EDITOR_HTML, content_type="text/html")

    async def saved(_request: web.Request) -> web.Response:
        """Every page's text, by id."""
        return web.json_response(
            {path.stem: path.read_text(encoding="utf-8") for path in sorted(pages.glob("*.yaml"))}
        )

    async def words(_request: web.Request) -> web.Response:
        """The types of element to add, and what to complete: names, and the entities
        with their states."""
        try:
            defs, alerts = load_shared(directory)
        except ConfigError:  # shown with the drawing
            defs, alerts = Defs(), Alerts()
        entities = dict.fromkeys(defs.placeholders, "") | {
            entity: f"{now.state} {now.attributes.get('unit_of_measurement') or ''}".strip()
            for entity, now in state.items()
            if "#" not in entity  # no statistics
        }
        known = vocabulary(defs, alerts)
        known["values"]["attribute"] = sorted({a for e in state.values() for a in e.attributes})
        return web.json_response(
            {
                "add": element_types(defs),
                "entities": dict(sorted(entities.items())),
                **known,
            }
        )

    async def render(request: web.Request) -> web.Response:
        path, message = await body(request)
        return web.json_response(drawn(path, message["text"]))

    async def edit(request: web.Request) -> web.Response:
        """The page's text with some coordinates changed."""
        _path, message = await body(request)
        changes = [(c["path"], c["value"]) for c in message["changes"]]
        return web.json_response({"text": change(message["text"], changes)})

    async def insert(request: web.Request) -> web.Response:
        """The page's text with a new element: one of ``type``, or a line between the
        two ports in ``ends``."""
        _path, message = await body(request)
        if ends := message.get("ends"):
            kind, keys = "line", {"from": ends[0], "to": ends[1]}
        else:
            kind = message["type"]
            keys = template(kind, *load_shared(directory))
        return web.json_response({"text": add(message["text"], kind, keys)})

    async def copy(request: web.Request) -> web.Response:
        """The page's text with a copy of an element."""
        _path, message = await body(request)
        return web.json_response({"text": duplicate(message["text"], message["id"])})

    async def delete(request: web.Request) -> web.Response:
        """The page's text without an element and its lines, and the ids that went."""
        _path, message = await body(request)
        text, gone = remove(message["text"], message["id"])
        return web.json_response({"text": text, "gone": gone})

    async def save(request: web.Request) -> web.Response:
        """Write a page, unless it has errors or its file no longer holds ``base``,
        the text the browser started from (``null``: a new page)."""
        path, message = await body(request)
        if drawn(path, message["text"])["issues"]:
            raise web.HTTPConflict(text="not saved: the page has errors")
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current != message["base"]:
            raise web.HTTPConflict(text=f"not saved: {path.name} has changed on disk")
        pages.mkdir(exist_ok=True)
        path.write_text(message["text"], encoding="utf-8")
        return web.Response(status=204)

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/pages", saved)
    app.router.add_post("/render", render)
    app.router.add_get("/words", words)
    app.router.add_post("/change", edit)
    app.router.add_post("/add", insert)
    app.router.add_post("/duplicate", copy)
    app.router.add_post("/delete", delete)
    app.router.add_post("/save", save)
    return app
