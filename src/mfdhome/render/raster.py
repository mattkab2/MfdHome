"""Rasterization for panels: SVG to an image in a panel's colors, encoded as PNG
or QOI."""

from __future__ import annotations

import io
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import cast

import resvg_py
from PIL import Image

from mfdhome.render.panels import RGB, PanelProfile

#: Fonts bundled with the library, so renders are identical on every machine.
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"


def rasterize(svg: str, panel: PanelProfile, background: str) -> bytes:
    """Render ``svg`` for ``panel`` as PNG bytes (see :func:`panel_image`)."""
    return encode_png(panel_image(svg, panel, background))


def panel_image(svg: str, panel: PanelProfile, background: str) -> Image.Image:
    """Render ``svg`` (at its own pixel size) as a palette image of ``panel``'s colors,
    or as an RGB image for a full-color panel.

    Only the bundled fonts are used, never system fonts. ``background`` fills
    any margin around a page whose shape differs from the display's. Panels
    without intermediate tones are drawn without antialiasing, so edges never
    quantize to unrelated colors.
    """
    if not panel.colors:
        return rgb_image(svg, background)
    return quantize(_render(svg, background, panel.antialias), panel)


def rgb_image(svg: str, background: str) -> Image.Image:
    """Render ``svg`` (at its own pixel size) in full color, antialiased, with the
    bundled fonts: for a full-color panel, or a browser display in a recording."""
    return _render(svg, background, smooth=True).convert("RGB")


def _render(svg: str, background: str, smooth: bool) -> Image.Image:
    png = resvg_py.svg_to_bytes(
        svg_string=svg,
        background=background,
        skip_system_fonts=True,
        font_dirs=[str(FONT_DIR)],
        monospace_family="DejaVu Sans Mono",
        shape_rendering="geometric_precision" if smooth else "crisp_edges",
        text_rendering="geometric_precision" if smooth else "optimize_speed",
    )
    return Image.open(io.BytesIO(png))


def quantize(image: Image.Image, panel: PanelProfile) -> Image.Image:
    """Map every pixel of ``image`` to the nearest ``panel`` color, without dithering.

    Returns a palette (``P`` mode) image whose palette is exactly the panel's
    colors, so the PNG encoder can use 1, 2 or 4 bits per pixel.
    """
    # Exact nearest color (Pillow's own palette quantizer only approximates),
    # computed once per distinct color: rendered pages have few of them.
    rgb = image.convert("RGB")
    palette = panel.rgb()
    return _quantize_by_band(rgb, palette) or _quantize_by_pixel(rgb, palette)


def _quantize_by_pixel(rgb: Image.Image, palette: tuple[RGB, ...]) -> Image.Image:
    """:func:`quantize`'s mapping, one pixel at a time (the slow, general way)."""
    data = rgb.tobytes()
    index: dict[bytes, int] = {}
    out = bytearray(rgb.width * rgb.height)
    for i in range(len(out)):
        pixel = data[3 * i : 3 * i + 3]
        found = index.get(pixel)
        if found is None:
            found = index[pixel] = _nearest(pixel, palette)
        out[i] = found
    return _indexed(rgb.size, bytes(out), palette)


def _quantize_by_band(rgb: Image.Image, palette: tuple[RGB, ...]) -> Image.Image | None:
    """The same mapping as :func:`quantize`, done in Pillow's C code: when one band
    (gray, red, green or blue) alone tells the image's colors apart, as on a gray
    page, a 256-entry table on that band does the mapping. ``None`` when no band
    does, or the image has too many colors to check."""
    colors = rgb.getcolors(maxcolors=4096)
    if colors is None:
        return None
    # Each distinct color as its 3 bytes, in a one-row image to convert like the page.
    distinct = [bytes(cast(RGB, color)) for _, color in colors]
    sample = Image.frombytes("RGB", (len(distinct), 1), b"".join(distinct))
    for convert in (_gray, *(_band(i) for i in range(3))):
        values = list(convert(sample).tobytes())
        if len(set(values)) == len(distinct):
            table = [0] * 256
            for value, color in zip(values, distinct, strict=True):
                table[value] = _nearest(color, palette)
            return _indexed(rgb.size, convert(rgb).point(table).tobytes(), palette)
    return None


def _gray(image: Image.Image) -> Image.Image:
    return image.convert("L")


def _band(index: int) -> Callable[[Image.Image], Image.Image]:
    return lambda image: image.getchannel(index)


def _indexed(size: tuple[int, int], indices: bytes, palette: tuple[RGB, ...]) -> Image.Image:
    """A palette image of ``indices`` into ``palette``."""
    result = Image.frombytes("P", size, indices)
    result.putpalette([v for color in palette for v in color])
    return result


def _nearest(pixel: bytes, palette: tuple[RGB, ...]) -> int:
    """Index of the palette color closest to ``pixel`` (Euclidean RGB; first wins ties)."""
    distances = [sum((a - b) ** 2 for a, b in zip(color, pixel, strict=True)) for color in palette]
    return distances.index(min(distances))


def encode_png(image: Image.Image) -> bytes:
    """Encode ``image`` as PNG, with no timestamps or other varying metadata. A
    palette image is packed as small as it goes; a full-color one, which may be
    redrawn every second, is a few percent larger in a fraction of the time."""
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=image.mode == "P")
    return out.getvalue()


def encode_qoi(image: Image.Image) -> bytes:
    """Encode a palette (from :func:`quantize`) or RGB image as an RGB QOI image.

    Byte for byte what a reference QOI encoder writes, but a run of one color
    is handled in one step rather than pixel by pixel: pages are a few colors
    in long runs. QOI decodes several times faster than PNG on an ESP32.
    """
    width, height = image.size
    out = bytearray(b"qoif")
    out += width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes((3, 0))  # RGB, sRGB
    seen: list[tuple[int, ...] | None] = [None] * 64  # recent colors by hash
    previous: tuple[int, ...] = (0, 0, 0)
    for pixel, count in _runs(image):
        if pixel != previous:
            r, g, b = pixel
            slot = (r * 3 + g * 5 + b * 7 + 255 * 11) % 64
            if seen[slot] == pixel:
                out.append(slot)  # QOI_OP_INDEX
            else:
                seen[slot] = pixel
                out += _qoi_change(pixel, previous)
            previous = pixel
            count -= 1
        full, rest = divmod(count, 62)  # QOI_OP_RUN holds at most 62 pixels
        out += b"\xfd" * full
        if rest:
            out.append(0xC0 | (rest - 1))
    return bytes(out + bytes(7) + b"\x01")


#: Runs of one pixel in an image's bytes: a palette index, or an RGB triple.
_INDEX_RUNS = re.compile(rb"(.)\1*", re.DOTALL)
_RGB_RUNS = re.compile(rb"(...)\1*", re.DOTALL)


def _runs(image: Image.Image) -> Iterator[tuple[tuple[int, ...], int]]:
    """Each run of one color in a palette or RGB image, as the color and its length."""
    data = image.tobytes()
    if image.mode == "P":
        palette = image.getpalette() or []
        colors = [tuple(palette[i : i + 3]) for i in range(0, len(palette), 3)]
        for match in _INDEX_RUNS.finditer(data):
            yield colors[match[1][0]], match.end() - match.start()
    else:
        for match in _RGB_RUNS.finditer(data):
            yield tuple(match[1]), (match.end() - match.start()) // 3


def _qoi_change(pixel: tuple[int, ...], previous: tuple[int, ...]) -> bytes:
    """The QOI op for ``pixel`` after ``previous``: a small difference, a luma
    difference or the full color (QOI_OP_DIFF, QOI_OP_LUMA, QOI_OP_RGB)."""
    dr, dg, db = (((a - b + 128) & 255) - 128 for a, b in zip(pixel, previous, strict=True))
    if -2 <= dr < 2 and -2 <= dg < 2 and -2 <= db < 2:
        return bytes((0x40 | (dr + 2) << 4 | (dg + 2) << 2 | (db + 2),))
    dr_dg, db_dg = dr - dg, db - dg
    if -32 <= dg < 32 and -8 <= dr_dg < 8 and -8 <= db_dg < 8:
        return bytes((0x80 | (dg + 32), (dr_dg + 8) << 4 | (db_dg + 8)))
    return bytes((0xFE, *pixel))
