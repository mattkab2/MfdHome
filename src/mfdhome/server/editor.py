"""The config builder (``mfdhome edit``): a page's YAML beside a drawing of it.

The browser holds the text and sends it here to be checked and drawn, so the
server keeps no copy of a page being edited. Shared definitions and alerts are
read again for every drawing, so that edits to those files show at once.
Pages are written only by a save. Serve it on this machine only.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

from aiohttp import web

from mfdhome.config import Config, ConfigError
from mfdhome.config.edit import move, outline
from mfdhome.config.load import PAGE_ID, PAGES_DIR, load_page, load_shared
from mfdhome.mfd.display import Display
from mfdhome.model.page import LineElement, Page
from mfdhome.model.state import StateSnapshot
from mfdhome.server.runtime import Runtime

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


def drawing(page: Page, svg: str, text: str) -> dict[str, Any]:
    """What the browser needs to show ``page`` and drag what is on it: its elements'
    places in ``text`` (a line's with its route) and every coordinate."""
    lines, handles = outline(text)
    routes = {e.id: e.points for e in page.elements if isinstance(e, LineElement)}
    return {
        "svg": svg,
        "elements": [{"id": e, "line": n, "route": routes.get(e)} for e, n in lines.items()],
        "handles": [asdict(handle) for handle in handles],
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

    async def render(request: web.Request) -> web.Response:
        path, message = await body(request)
        return web.json_response(drawn(path, message["text"]))

    async def drag(request: web.Request) -> web.Response:
        """The page's text with one coordinate changed."""
        _path, message = await body(request)
        x, y = message["to"]
        return web.json_response({"text": move(message["text"], message["path"], (x, y))})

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
    app.router.add_post("/move", drag)
    app.router.add_post("/save", save)
    return app
