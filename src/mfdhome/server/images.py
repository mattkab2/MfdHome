"""PNG and QOI snapshots for e-paper displays.

The server paces an e-paper display's redraws: the device may poll as often as
it likes (every 30 s, say), and keeps getting the same image (a 304 with its
ETag) until the display's ``refresh`` has passed or something besides
measurements changes (an alert, an acknowledgement, a key press, the page; see
``Runtime.signature``). So new alerts appear within a poll while the panel
still redraws rarely. An image is rendered from values averaged over the
display's window and carries an "as of" stamp showing when its content last
changed as seen at a render, so an unchanged page yields the same image. A
device that cannot reach the server marks that itself (see docs/running.md).
Each image is served as PNG and as QOI, which an ESP32 decodes about twice
as fast.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import statistics
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise

from mfdhome.render.panels import PANELS, PanelProfile
from mfdhome.render.raster import encode_png, encode_qoi, panel_image
from mfdhome.server.runtime import Runtime
from mfdhome.themes.builtin import THEMES

logger = logging.getLogger(__name__)

#: Fetch intervals remembered per display, to notice a device polling at the wrong rate.
FETCH_HISTORY = 5
#: A device's typical fetch interval may be this many times its ``refresh`` before
#: the server warns (polling more often is fine: the server paces redraws).
DRIFT = 2.0


@dataclass(frozen=True)
class Image:
    """A rendered image as PNG and QOI, and its entity tag (a hash of the PNG)."""

    png: bytes
    qoi: bytes
    etag: str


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
    """Tracks content changes and caches the current image for each e-paper display."""

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        self._content: dict[str, str] = {}
        self._changed_at: dict[str, datetime] = {}
        self._image: dict[str, tuple[str, Image]] = {}
        self._rendered: dict[str, tuple[datetime, tuple[object, ...]]] = {}
        self._fetches: dict[str, deque[datetime]] = {}
        self._drifting: set[str] = set()

    def observe(self, display_id: str, now: datetime) -> None:
        """Note the time if the display's content (the page without its stamp) changed."""
        content = self.runtime.render(display_id, now=now)
        if content != self._content.get(display_id):
            self._content[display_id] = content
            self._changed_at[display_id] = now

    def changed_at(self, display_id: str) -> datetime | None:
        """When the display's content last changed, if it has been observed."""
        return self._changed_at.get(display_id)

    async def image(self, display_id: str, now: datetime) -> Image:
        """The display's current image: the last one while it's fresh (within the
        display's ``refresh`` and nothing but measurements changed), otherwise
        rendered anew, and rasterized only when its SVG changed."""
        self._fetched(display_id, now)
        display = self.runtime.config.displays[display_id]
        assert display.panel is not None
        signature = self.runtime.signature(display_id)
        cached = self._image.get(display_id)
        rendered = self._rendered.get(display_id)
        stale = (
            rendered is None
            or rendered[1] != signature
            or (display.refresh is not None and now - rendered[0] >= display.refresh)
        )
        if cached is not None and not stale:
            return cached[1]
        self._rendered[display_id] = (now, signature)
        self.observe(display_id, now)
        stamp = stamp_text(self._changed_at[display_id], display.average)
        svg = self.runtime.render(display_id, stamp, now=now)
        if cached is not None and cached[0] == svg:
            return cached[1]
        background = THEMES[display.theme].background
        png, qoi = await asyncio.to_thread(_encode, svg, PANELS[display.panel], background)
        image = Image(png, qoi, hashlib.sha256(png).hexdigest()[:32])
        self._image[display_id] = (svg, image)
        return image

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
                " poll at least that often (every 30s is fine: the server paces redraws)",
                display_id,
                typical,
                expected,
            )


def _encode(svg: str, panel: PanelProfile, background: str) -> tuple[bytes, bytes]:
    """``svg`` rasterized for ``panel``, as PNG and as QOI."""
    image = panel_image(svg, panel, background)
    return encode_png(image), encode_qoi(image)
