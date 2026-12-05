"""Rasterization for e-paper: SVG to PNG, quantized to a panel's palette."""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path
from typing import cast

import resvg_py
from PIL import Image

from mfdhome.render.panels import RGB, PanelProfile

#: Fonts bundled with the library, so renders are identical on every machine.
FONT_DIR = Path(__file__).resolve().parent.parent / "fonts"


def rasterize(svg: str, panel: PanelProfile, background: str) -> bytes:
    """Render ``svg`` (at its own pixel size) for ``panel`` and return PNG bytes.

    Only the bundled fonts are used, never system fonts. ``background`` fills
    any margin around a page whose shape differs from the display's. Panels
    without intermediate tones are drawn without antialiasing, so edges never
    quantize to unrelated colors.
    """
    smooth = panel.antialias
    png = resvg_py.svg_to_bytes(
        svg_string=svg,
        background=background,
        skip_system_fonts=True,
        font_dirs=[str(FONT_DIR)],
        monospace_family="DejaVu Sans Mono",
        shape_rendering="geometric_precision" if smooth else "crisp_edges",
        text_rendering="geometric_precision" if smooth else "optimize_speed",
    )
    return encode_png(quantize(Image.open(io.BytesIO(png)), panel))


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
    """Encode ``image`` as PNG, with no timestamps or other varying metadata."""
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()
