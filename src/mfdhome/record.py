"""``mfdhome record``: a scenario played to each display's frames, to share without a
server: numbered PNGs and an animated GIF per display.

A frame is drawn whenever what a display shows changes (alerts, captions,
values; a panel's "as of" stamp alone doesn't count), each held for a time
that follows the scenario's (clamped, so a long hold doesn't stall the GIF).
E-paper displays are drawn in their panel's palette, browser displays in full
color. Attention cues (flashing, pulsing) show steady.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

from mfdhome.config.load import Config
from mfdhome.render.panels import PANELS
from mfdhome.render.raster import encode_png, panel_image, rgb_image
from mfdhome.server.images import stamp_text
from mfdhome.simulate import play
from mfdhome.sources.scenario import Scenario
from mfdhome.themes.builtin import THEMES

#: How long a frame shows, per minute of scenario time it covers, and its limits.
PER_MINUTE = timedelta(seconds=1)
SHORTEST = timedelta(seconds=2.5)  # long enough to read a caption
LONGEST = timedelta(seconds=5)


@dataclass(frozen=True)
class Frame:
    """What a display showed from ``at`` into the scenario."""

    at: timedelta
    image: Image.Image


def frames(
    config: Config,
    scenario: Scenario,
    start: datetime,
    displays: Sequence[str],
    until: timedelta | None = None,
) -> dict[str, list[Frame]]:
    """Each display's frames as ``scenario`` plays (see :func:`mfdhome.simulate.play`)."""
    out: dict[str, list[Frame]] = {d: [] for d in displays}
    shown: dict[str, str] = {}
    for moment, runtime in play(config, scenario, start, until):
        for display_id in displays:
            display = config.displays[display_id]
            svg = runtime.render(display_id, now=moment.now)
            if svg == shown.get(display_id):
                continue
            shown[display_id] = svg
            background = THEMES[display.theme].background
            if display.panel is None:
                image = rgb_image(svg, background)
            else:
                stamped = runtime.render(
                    display_id, stamp_text(moment.now, display.average), now=moment.now
                )
                image = panel_image(stamped, PANELS[display.panel], background)
            out[display_id].append(Frame(moment.at, image))
    return out


def durations(shots: Sequence[Frame]) -> list[int]:
    """Milliseconds each frame shows: its scenario time at :data:`PER_MINUTE`, within
    :data:`SHORTEST` and :data:`LONGEST` (the last frame the longest)."""
    out = []
    for shot, after in zip(shots, [*shots[1:], None], strict=True):
        covered = (after.at - shot.at) if after else timedelta(minutes=10**6)
        shown = min(max(covered / timedelta(minutes=1) * PER_MINUTE, SHORTEST), LONGEST)
        out.append(int(shown.total_seconds() * 1000))
    return out


def _gif_frame(image: Image.Image) -> Image.Image:
    """A frame as GIF wants it: a palette image (panels already are), never dithered."""
    if image.mode == "P":
        return image
    return image.quantize(256, Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)


def write(shots: Sequence[Frame], folder: Path, gif: Path) -> None:
    """Write ``shots`` as ``folder/0001.png``, ... and one animated ``gif``."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("[0-9][0-9][0-9][0-9].png"):
        old.unlink()
    for i, shot in enumerate(shots, 1):
        (folder / f"{i:04}.png").write_bytes(encode_png(shot.image))
    first, *rest = [_gif_frame(s.image) for s in shots]
    first.save(gif, save_all=True, append_images=rest, duration=durations(shots), loop=0)
