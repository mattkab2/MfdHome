"""PNG and QOI snapshots for displays with a panel: e-paper, or a color LCD.

The server paces such a display's redraws: the device may poll as often as
it likes (every 30 s, say), and keeps getting the same image (a 304 with its
ETag) until the display's ``refresh`` has passed or something besides
measurements changes: an alert, an acknowledgement, a key press, the page (see
``Runtime.signature``), or the state of something on the page, such as a door
(see ``render.page.page_states``). So these appear within a poll while the panel
still redraws rarely. Lines may flicker around a threshold, so a change to one
waits until the image is ``LINE_GAP`` old. An image is rendered from values averaged over the
display's window, if it has one, and carries an "as of" stamp showing when its content last
changed as seen at a render, so an unchanged page yields the same image. A
device that cannot reach the server marks that itself (see docs/e-paper.md and docs/lcd.md).
Each image is served as PNG or as QOI, which an ESP32 decodes about twice
as fast. It is encoded in the format its device last asked for, and in the
other only when asked.

Whenever an e-paper display gets a new image, the pages its keys would open (PREV,
NEXT, ALERTS) are rendered ahead in the background, so the fetch after a key
press finds its image ready. A page rendered ahead is used only while nothing
but measurements has changed since and its ``refresh`` hasn't passed; its
stamp shows when it was rendered. The current page is also rendered ahead as the
LOCK key would leave it, from the readings and stamp it shows, so locking changes
nothing on the panel but that key (which the device then redraws alone).
That hides how slowly e-paper redraws. A ``live`` panel (a color LCD) redraws at
once and may do so every second, so its pages are rendered only when shown.

Each image keeps its touch zones (:func:`mfdhome.render.zones.touch_map`), so a
touch reported by the panel is placed on the image it was showing.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import statistics
import time
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Literal

from PIL import Image as PillowImage

from mfdhome.mfd.display import Display
from mfdhome.mfd.keys import Action
from mfdhome.model.state import StateSnapshot
from mfdhome.render.page import PageStates
from mfdhome.render.panels import PANELS
from mfdhome.render.raster import encode_png, encode_qoi, panel_image
from mfdhome.render.zones import TouchMap
from mfdhome.server.runtime import Runtime

type Format = Literal["png", "qoi"]

logger = logging.getLogger(__name__)

#: Fetch intervals remembered per display, to notice a device polling at the wrong rate.
FETCH_HISTORY = 5
#: A device's typical fetch interval may be this many times its ``refresh`` before
#: the server warns (polling more often is fine: the server paces redraws).
DRIFT = 2.0
#: Shortest time from an image to one redrawn only because a line's state changed.
LINE_GAP = timedelta(seconds=60)


@dataclass(frozen=True)
class Image:
    """A rendered image, its entity tag (a hash of its pixels, so the same in every
    format), and the formats it has been encoded in."""

    pixels: PillowImage.Image
    etag: str
    _encoded: dict[Format, bytes] = field(default_factory=dict)

    def encode(self, format: Format) -> bytes:
        """The image as a file in ``format``, encoded the first time it's asked for
        (slow enough to belong in a worker thread)."""
        if format not in self._encoded:
            encoder = encode_png if format == "png" else encode_qoi
            self._encoded[format] = encoder(self.pixels)
        return self._encoded[format]


@dataclass(frozen=True)
class _Basis:
    """What an image was rendered from: when, the display's signature and the page's
    states."""

    at: datetime
    signature: tuple[object, ...]
    states: PageStates

    def outdated(self, now: _Basis, refresh: timedelta | None) -> bool:
        """Whether the image should be redrawn, were it rendered from ``now``."""
        age = now.at - self.at
        return (
            self.signature != now.signature
            or self.states.glyphs != now.states.glyphs
            or (self.states.lines != now.states.lines and age >= LINE_GAP)
            or (refresh is not None and age >= refresh)
        )


@dataclass(frozen=True)
class _Ahead:
    """A page rendered ahead from ``basis``, with the signature its display will have
    once it shows the page: the time its stamp shows, the ``state`` it's drawn from,
    its SVG without the stamp (``content``), with it, the image and its touch zones."""

    basis: _Basis
    changed_at: datetime
    state: StateSnapshot
    content: str
    svg: str
    image: Image
    touch: TouchMap


def window_text(window: timedelta) -> str:
    """A window as a short label: ``5M``, ``30S``, ``1H``, ``90S``."""
    seconds = round(window.total_seconds())
    for unit, size in (("H", 3600), ("M", 60)):
        if seconds % size == 0:
            return f"{seconds // size}{unit}"
    return f"{seconds}S"


def stamp_text(when: datetime, average: timedelta | None = None) -> str:
    """``"AS OF 14:05"`` in the server's local time; for an averaging display,
    ``"AVG 5M"`` above it, so nobody takes the values for live ones."""
    stamp = f"AS OF {when.astimezone():%H:%M}"
    return stamp if average is None else f"AVG {window_text(average)}\n{stamp}"


class PanelImages:
    """Tracks content changes and caches the current image for each display with a panel."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self._content: dict[str, str] = {}
        self._changed_at: dict[str, datetime] = {}
        self._image: dict[str, tuple[str, Image]] = {}
        self._format: dict[str, Format] = {}
        self._touch: dict[str, TouchMap] = {}
        self._state: dict[str, StateSnapshot] = {}
        self._rendered: dict[str, _Basis] = {}
        self._fetches: dict[str, deque[datetime]] = {}
        self._drifting: set[str] = set()
        self._ahead: dict[str, dict[str, _Ahead]] = {}
        self._jobs: dict[str, dict[str, asyncio.Task[None]]] = {}

    def observe(self, display_id: str, now: datetime) -> None:
        """Note the time if the display's content (the page without its stamp) changed."""
        content = self.runtime.render(display_id, now=now)
        if content != self._content.get(display_id):
            self._content[display_id] = content
            self._changed_at[display_id] = now

    def changed_at(self, display_id: str) -> datetime | None:
        """When the display's content last changed, if it has been observed."""
        return self._changed_at.get(display_id)

    async def image(self, display_id: str, now: datetime, format: Format) -> Image:
        """The display's current image: the last one while it's fresh (within the
        display's ``refresh`` and only measurements changed), otherwise
        the page as rendered ahead if that still fits, or rendered anew, and
        rasterized only when its SVG changed. A new image starts rendering the
        pages the display's keys would open next, unless its panel is ``live``.
        New images are encoded as ``format``, the one the device asks for."""
        self._format[display_id] = format
        self._fetched(display_id, now)
        display = self.runtime.config.displays[display_id]
        assert display.panel is not None
        basis = self._basis(display_id, now)
        cached = self._image.get(display_id)
        rendered = self._rendered.get(display_id)
        if cached and rendered and not rendered.outdated(basis, display.refresh):
            return cached[1]
        ahead = await self._rendered_ahead(display_id, basis)
        if ahead is not None:
            self._rendered[display_id] = ahead.basis
            self._content[display_id] = ahead.content
            self._changed_at[display_id] = ahead.changed_at
            self._state[display_id] = ahead.state
            self._image[display_id] = (ahead.svg, ahead.image)
            self._touch[display_id] = ahead.touch
            image = ahead.image
        else:
            image = await self._render(display_id, basis)
        if not PANELS[display.panel].live:
            self._render_ahead(display_id, now)
        return image

    def _basis(self, display_id: str, now: datetime, page: str | None = None) -> _Basis:
        """What the display's image would be rendered from at ``now``, on its current
        page or on ``page`` once a key opens it."""
        runtime = self.runtime
        signature = runtime.signature(display_id, page)
        return _Basis(now, signature, runtime.states(display_id, now, page))

    async def _render(self, display_id: str, basis: _Basis) -> Image:
        """Render the display's current page, rasterizing only when its SVG changed."""
        now = basis.at
        display = self.runtime.config.displays[display_id]
        cached = self._image.get(display_id)
        self._rendered[display_id] = basis
        self._state[display_id] = self.runtime.view(display_id, now)
        self.observe(display_id, now)
        # A chart shows live readings, even on a display that averages.
        average = None if display_id in self.runtime.charts else display.average
        stamp = stamp_text(self._changed_at[display_id], average)
        svg = self.runtime.render(display_id, stamp, now=now)
        self._touch[display_id] = self.runtime.touch_map(display_id, stamp, now=now)
        if cached is not None and cached[0] == svg:
            return cached[1]
        began = time.perf_counter()
        image = await self._rasterize(svg, display)
        if display_id in self.runtime.charts:
            spent = time.perf_counter() - began
            logger.info("chart image for %s made in %.2fs", display_id, spent)
        self._image[display_id] = (svg, image)
        return image

    async def _rendered_ahead(self, display_id: str, basis: _Basis) -> _Ahead | None:
        """The display's current page as rendered ahead, unless it's outdated by
        ``basis``. Waits for it if it's still being rendered."""
        page = self.runtime.selected[display_id]
        job = self._jobs.get(display_id, {}).get(page)
        if job is not None and not job.done():
            await asyncio.wait({job})
        ahead = self._ahead.get(display_id, {}).get(page)
        refresh = self.runtime.config.displays[display_id].refresh
        return None if ahead is None or ahead.basis.outdated(basis, refresh) else ahead

    def _render_ahead(self, display_id: str, now: datetime) -> None:
        """Start rendering the pages the display's keys would open, and the current
        one as LOCK would leave it, dropping those rendered (or being rendered) for
        an earlier image."""
        for job in self._jobs.pop(display_id, {}).values():
            job.cancel()
        self._ahead[display_id] = {}
        self._jobs[display_id] = {
            page: asyncio.create_task(self._render_page_ahead(display_id, page, now))
            for page in self.runtime.destinations(display_id)
        }
        if Action.LOCK in self.runtime.actions(display_id):
            # Never a destination, so the current page's place is free.
            self._jobs[display_id][self.runtime.selected[display_id]] = asyncio.create_task(
                self._render_lock_ahead(display_id)
            )

    async def _render_lock_ahead(self, display_id: str) -> None:
        """Render the current page with its lock toggled and all else as shown."""
        runtime, page = self.runtime, self.runtime.selected[display_id]
        shown = self._rendered[display_id]
        at = shown.at
        if runtime.signature(display_id) != shown.signature:
            return  # changed since: the next fetch renders anew
        locked = not runtime.locked[display_id]
        changed_at, state = self._changed_at[display_id], self._state[display_id]
        touch = self._touch[display_id]  # the lock moves nothing
        display = runtime.config.displays[display_id]
        try:
            signature = runtime.signature(display_id, locked=locked)
            basis = replace(shown, signature=signature)
            stamp = stamp_text(changed_at, display.average)
            content = runtime.render(display_id, now=at, locked=locked, state=state)
            svg = runtime.render(display_id, stamp, now=at, locked=locked, state=state)
            image = await self._rasterize(svg, display)
        except Exception:
            logger.exception("could not render the lock ahead for display %s", display_id)
            return
        self._ahead[display_id][page] = _Ahead(basis, changed_at, state, content, svg, image, touch)

    async def _render_page_ahead(self, display_id: str, page: str, now: datetime) -> None:
        display = self.runtime.config.displays[display_id]
        try:
            basis = self._basis(display_id, now, page)
            state = self.runtime.view(display_id, now)
            content = self.runtime.render(display_id, now=now, page=page)
            stamp = stamp_text(now, display.average)
            svg = self.runtime.render(display_id, stamp, now=now, page=page)
            touch = self.runtime.touch_map(display_id, stamp, now=now, page=page)
            image = await self._rasterize(svg, display)
        except Exception:
            logger.exception("could not render page %s ahead for display %s", page, display_id)
            return
        self._ahead[display_id][page] = _Ahead(basis, now, state, content, svg, image, touch)

    async def _rasterize(self, svg: str, display: Display) -> Image:
        """``svg`` as the display's panel image, rasterized and encoded in the format
        its device asks for, in a worker thread."""
        background = self.runtime.config.theme(display.id).background
        format = self._format[display.id]
        return await asyncio.to_thread(_draw, svg, display, background, format)

    def touch(self, display_id: str) -> TouchMap | None:
        """The touch zones of the display's last image (``None`` before its first)."""
        return self._touch.get(display_id)

    async def ready(self, display_id: str) -> list[str]:
        """Wait for the pages being rendered ahead for a display; the ones ready,
        in the order of its keys."""
        jobs = self._jobs.get(display_id, {})
        if jobs:
            await asyncio.wait(jobs.values())
        ahead = self._ahead.get(display_id, {})
        return [page for page in jobs if page in ahead]

    async def close(self) -> None:
        """Stop rendering ahead (when the server shuts down)."""
        jobs = [job for pages in self._jobs.values() for job in pages.values()]
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.wait(jobs)
        self._jobs.clear()

    def _fetched(self, display_id: str, now: datetime) -> None:
        """Warn once when a device typically fetches much less often than its
        ``refresh``: it then shows images older than their averages, and alerts
        late. (More often is fine.) The median of recent intervals ignores the
        extra fetch after a key press.
        """
        refresh = self.runtime.config.displays[display_id].refresh
        fetches = self._fetches.setdefault(display_id, deque(maxlen=FETCH_HISTORY + 1))
        fetches.append(now)
        if refresh is None or len(fetches) <= FETCH_HISTORY:
            return
        typical = statistics.median((b - a).total_seconds() for a, b in pairwise(fetches))
        expected = refresh.total_seconds()
        if typical <= expected * DRIFT:
            self._drifting.discard(display_id)
        elif display_id not in self._drifting:
            self._drifting.add(display_id)
            logger.warning(
                "display %s fetches about every %.0fs, but its refresh is %.0fs;"
                " poll at least that often (more often is fine: the server paces redraws)",
                display_id,
                typical,
                expected,
            )


def _draw(svg: str, display: Display, background: str, format: Format) -> Image:
    """``svg`` rasterized for the display's panel, and encoded as ``format``."""
    assert display.panel is not None
    pixels = panel_image(svg, PANELS[display.panel], background)
    digest = hashlib.sha256(pixels.tobytes())
    digest.update(bytes(pixels.getpalette() or ()))
    image = Image(pixels, digest.hexdigest()[:32])
    image.encode(format)
    return image
