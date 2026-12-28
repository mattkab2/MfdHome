"""Rasterization to panel images: palette compliance, fonts, margins, snapshots."""

import io
from dataclasses import replace

import pytest
from PIL import Image
from syrupy.assertion import SnapshotAssertion

from mfdhome.model import Status
from mfdhome.render import render_page
from mfdhome.render.controls import Controls
from mfdhome.render.panels import GRAY16, MONO, PANELS, SPECTRA6, PanelProfile
from mfdhome.render.raster import (
    _quantize_by_band,
    _quantize_by_pixel,
    encode_qoi,
    panel_image,
    quantize,
    rasterize,
    rgb_image,
)
from mfdhome.themes import EINK_COLOR, EINK_MONO, LCD, Target, Theme
from mfdhome.themes.theme import Attention, AttentionKind
from tests.support import board_from, config_page, fixture_state, image_colors, view

#: A common 7.5" panel.
PANEL_800 = Target("eink", 800, 480)
#: The panels with a palette of their own (e-paper).
PALETTES = [p for p in PANELS.values() if p.colors]


def _electrical(target: Target = PANEL_800, theme: Theme = EINK_MONO) -> str:
    """An e-ink frame of the islanded house: hatching, a dashed core, the banner
    between the key labels, and the "as of" stamp."""
    board = board_from("electrical_islanded")
    state = fixture_state("electrical_islanded")
    keys = Controls(alerts=Status.WARNING)
    page = config_page("electrical")
    return render_page(page, state, theme, target, view(board), keys, as_of="AS OF 14:05")


def _image(png: bytes) -> Image.Image:
    return Image.open(io.BytesIO(png))


@pytest.mark.parametrize("panel", [MONO, GRAY16], ids=lambda p: p.name)
def test_electrical_png_snapshot(panel: PanelProfile, png_snapshot: SnapshotAssertion) -> None:
    assert rasterize(_electrical(), panel, EINK_MONO.background) == png_snapshot


def test_color_png_snapshot(png_snapshot: SnapshotAssertion) -> None:
    png = rasterize(_electrical(theme=EINK_COLOR), SPECTRA6, EINK_COLOR.background)
    assert png == png_snapshot
    assert image_colors(_image(png)) <= set(SPECTRA6.colors)


def test_full_color_png_snapshot(png_snapshot: SnapshotAssertion) -> None:
    ring = replace(LCD, attention=Attention(AttentionKind.RING))  # as on any panel
    svg = _electrical(theme=ring)
    png = rasterize(svg, PANELS["rgb"], LCD.background)
    assert png == png_snapshot
    image = _image(png)
    assert image.mode == "RGB" and image.size == (800, 480)
    colors = image_colors(image)
    assert {LCD.background, LCD.colors[Status.WARNING]} <= colors
    assert colors - LCD.palette()  # smoothed edges
    assert "animation" not in svg


@pytest.mark.parametrize("panel", PALETTES, ids=lambda p: p.name)
def test_rasterized_page_uses_only_panel_colors(panel: PanelProfile) -> None:
    image = _image(rasterize(_electrical(), panel, EINK_MONO.background))
    assert image.size == (800, 480)
    assert image_colors(image) <= {c.lower() for c in panel.colors}


def test_panels_without_tones_are_not_antialiased() -> None:
    # Gray panels keep smoothed edges; on a 1-bit panel every pixel is a page color.
    assert len(image_colors(_image(rasterize(_electrical(), GRAY16, "#ffffff")))) > 2
    assert len(image_colors(_image(rasterize(_electrical(), MONO, "#ffffff")))) == 2


def test_rasterize_is_deterministic() -> None:
    svg = _electrical()
    assert rasterize(svg, GRAY16, "#ffffff") == rasterize(svg, GRAY16, "#ffffff")


def test_text_uses_the_bundled_font() -> None:
    # System fonts are skipped, so text only renders if the bundled font loads.
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="40">'
        '<rect width="200" height="40" fill="#ffffff"/>'
        '<text x="10" y="30" font-family="DejaVu Sans Mono, monospace" font-size="24"'
        ' fill="#000000">MFD</text></svg>'
    )
    assert "#000000" in image_colors(_image(rasterize(svg, MONO, "#ffffff")))


def test_margins_take_the_background_color() -> None:
    # A 5:3 page on a 2:1 panel is centered, with 67 px bands either side. (A
    # taller panel grows the canvas instead: see the annunciator band.)
    image = _image(rasterize(_electrical(Target("eink", 800, 400)), MONO, "#000000"))
    assert image.size == (800, 400)
    rgb = image.convert("RGB")
    assert image_colors(rgb.crop((0, 0, 64, 400))) == {"#000000"}
    assert image_colors(rgb.crop((70, 0, 100, 40))) == {"#ffffff"}  # the page's own paper


@pytest.mark.parametrize("panel", PALETTES, ids=lambda p: p.name)
def test_quantizing_by_band_matches_pixel_by_pixel(panel: PanelProfile) -> None:
    # A rendered gray page: one band tells its colors apart, so the fast path runs.
    rgb = _image(rasterize(_electrical(), GRAY16, "#ffffff")).convert("RGB")
    grays = Image.linear_gradient("L").resize((64, 256)).convert("RGB")
    for image in (rgb, grays):
        fast = _quantize_by_band(image, panel.rgb())
        assert fast is not None
        assert fast.tobytes() == _quantize_by_pixel(image, panel.rgb()).tobytes()


def test_quantizing_falls_back_when_no_band_tells_colors_apart() -> None:
    # Red and this green share a gray level; every color band repeats a value.
    image = Image.new("RGB", (4, 1))
    image.putdata([(0, 0, 0), (255, 0, 0), (0, 130, 0), (0, 0, 255)])
    assert _quantize_by_band(image, SPECTRA6.rgb()) is None
    expected = _quantize_by_pixel(image, SPECTRA6.rgb()).tobytes()
    assert quantize(image, SPECTRA6).tobytes() == expected


@pytest.mark.parametrize("theme", [EINK_MONO, EINK_COLOR], ids=lambda t: t.name)
def test_qoi_matches_a_reference_encoder(theme: Theme) -> None:
    # Pillow's own (slow, pixel by pixel) encoder; ours handles runs at once.
    panel = SPECTRA6 if theme is EINK_COLOR else GRAY16
    image = panel_image(_electrical(theme=theme), panel, theme.background)
    reference = io.BytesIO()
    image.convert("RGB").save(reference, format="QOI", colorspace="sRGB")
    qoi = encode_qoi(image)
    assert qoi == reference.getvalue()
    assert _image(qoi).convert("RGB").tobytes() == image.convert("RGB").tobytes()


def test_qoi_runs_longer_than_one_op_and_every_op_kind() -> None:
    # 100 white (runs of 62 and 38), then colors reached by index, diff, luma and RGB.
    colors = [(255, 255, 255), (254, 255, 255), (250, 255, 250), (0, 0, 0)]
    image = Image.new("P", (110, 1))
    image.putpalette([v for color in colors for v in color])
    image.frombytes(bytes([0] * 100 + [1, 2, 3, 0, 3, 1, 1, 2, 0, 0]))
    reference = io.BytesIO()
    image.convert("RGB").save(reference, format="QOI", colorspace="sRGB")
    assert encode_qoi(image) == reference.getvalue()
    assert encode_qoi(image.convert("RGB")) == reference.getvalue()


def test_qoi_of_a_full_color_page_matches_a_reference_encoder() -> None:
    image = rgb_image(_electrical(theme=LCD), LCD.background)
    reference = io.BytesIO()
    image.save(reference, format="QOI", colorspace="sRGB")
    assert encode_qoi(image) == reference.getvalue()
