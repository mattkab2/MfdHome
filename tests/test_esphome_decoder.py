"""The ESPHome example's QOI decoder (examples/esphome/mfd_framebuffer.h), built
with the host's C++ compiler: it writes exactly the page's grays onto a 4-bit
panel buffer, mirrored and inverted as the display says, and refuses broken
images. Skipped where no compiler is installed."""

import io
import random
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from mfdhome.model import Status
from mfdhome.render import render_page
from mfdhome.render.controls import Controls
from mfdhome.render.panels import GRAY16
from mfdhome.render.raster import encode_qoi, panel_image
from mfdhome.themes import EINK_GRAY, Target
from tests.support import board_from, config_page, fixture_state, view

ROOT = Path(__file__).parent.parent
COMPILER = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")

pytestmark = pytest.mark.skipif(COMPILER is None, reason="no C++ compiler")


@pytest.fixture(scope="module")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Path:
    assert COMPILER is not None
    exe = tmp_path_factory.mktemp("esphome") / "harness"
    source = Path(__file__).parent / "esphome_harness.cpp"
    include = ROOT / "examples" / "esphome"
    command = [COMPILER, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{include}"]
    subprocess.run([*command, str(source), "-o", str(exe)], check=True)
    return exe


def _decode(
    harness: Path, qoi: bytes, size: tuple[int, int], flags: tuple[bool, bool, bool]
) -> bytes | None:
    """The panel buffer the decoder writes, or None if it refuses the image."""
    args = [str(v) for v in (*size, *(int(f) for f in flags))]
    done = subprocess.run([harness, *args], input=qoi, capture_output=True)
    return done.stdout if done.returncode == 0 else None


def _changed(
    harness: Path,
    before: bytes,
    after: bytes,
    size: tuple[int, int],
    flags: tuple[bool, bool, bool],
) -> tuple[bytes, list[int]]:
    """The panel buffer after decoding one image over another, and the area marked
    as changed (x0, y0, x1, y1; empty if none)."""
    args = [str(v) for v in (*size, *(int(f) for f in flags), len(before))]
    done = subprocess.run([harness, *args], input=before + after, capture_output=True, check=True)
    return done.stdout, [int(v) for v in done.stderr.split()]


def _level(r: int, g: int, b: int) -> int:
    """A color's gray level (0-15), as the it8951 driver converts colors."""
    luma = (r * 77 + g * 151 + b * 29) >> 8
    return (luma * 241 + 2048) >> 12


def _panel(levels: bytes, size: tuple[int, int], flags: tuple[bool, bool, bool]) -> bytes:
    """``levels`` (one byte per pixel, row by row) as a 4-bit panel buffer: two
    pixels a byte, the even column in the high nibble."""
    width, height = size
    mirror_x, mirror_y, invert = flags
    stride = (width + 1) // 2
    out = bytearray(stride * height)
    for y in range(height):
        row = levels[y * width : (y + 1) * width]
        if invert:
            row = bytes(v ^ 0x0F for v in row)
        if mirror_x:
            row = row[::-1]
        row += b"\0" * (width % 2)  # an odd row's last nibble is left alone
        packed = bytes((row[i] << 4) | row[i + 1] for i in range(0, len(row), 2))
        at = (height - 1 - y if mirror_y else y) * stride
        out[at : at + stride] = packed
    return bytes(out)


def _page(size: tuple[int, int]) -> Image.Image:
    """The islanded house's electrical page in the panel's 16 grays."""
    board = board_from("electrical_islanded")
    svg = render_page(
        config_page("electrical"),
        fixture_state("electrical_islanded"),
        EINK_GRAY,
        Target("eink", *size),
        view(board),
        Controls(alerts=Status.WARNING),
        as_of="AS OF 14:05",
    )
    return panel_image(svg, GRAY16, EINK_GRAY.background)


FLAGS = [(False, False, False), (True, False, False), (False, True, False), (True, True, True)]


@pytest.mark.parametrize("flags", FLAGS, ids=lambda f: "mx={} my={} inv={}".format(*map(int, f)))
def test_decodes_a_page_to_its_grays(harness: Path, flags: tuple[bool, bool, bool]) -> None:
    size = (801, 481)  # odd: rows end on half a byte
    image = _page(size)
    palette = image.getpalette() or []
    levels = bytes(_level(*palette[3 * i : 3 * i + 3]) for i in image.tobytes())
    assert _decode(harness, encode_qoi(image), size, flags) == _panel(levels, size, flags)


@pytest.mark.parametrize("size", [(101, 37), (64, 3), (1, 5)], ids=lambda s: "{}x{}".format(*s))
def test_decodes_every_qoi_op(harness: Path, size: tuple[int, int]) -> None:
    # Pillow's encoder on noisy RGBA: runs, index, diff, luma, RGB and RGBA ops.
    rnd = random.Random(1)
    r = g = b = 128
    pixels = []
    for _ in range(size[0] * size[1]):
        k = rnd.random()
        if k < 0.3:
            pass  # a run
        elif k < 0.5:
            r, g, b = ((c + rnd.randint(-2, 1)) % 256 for c in (r, g, b))
        elif k < 0.7:
            d = rnd.randint(-30, 30)
            r, g, b = (
                (r + d + rnd.randint(-7, 7)) % 256,
                (g + d) % 256,
                (b + d + rnd.randint(-7, 7)) % 256,
            )
        else:
            r, g, b = rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)
        pixels.append((r, g, b, 255 if k < 0.95 else rnd.randrange(256)))
    image = Image.new("RGBA", size)
    image.putdata(pixels)
    qoi = io.BytesIO()
    image.save(qoi, format="QOI")
    levels = bytes(_level(r, g, b) for r, g, b, _ in pixels)
    for flags in FLAGS:
        assert _decode(harness, qoi.getvalue(), size, flags) == _panel(levels, size, flags)


@pytest.mark.parametrize("flags", FLAGS, ids=lambda f: "mx={} my={} inv={}".format(*map(int, f)))
def test_marks_only_what_changed(harness: Path, flags: tuple[bool, bool, bool]) -> None:
    size = (801, 481)
    before = _page(size)
    after = before.copy()
    background = before.getpixel((0, 0))
    ink = next(v for v in before.tobytes() if v != background)
    box = (601, 450, 680, 475)  # a key's worth, on odd edges
    after.paste(ink, box)
    after.putpixel((601, 450), background)
    after.putpixel((679, 474), background)
    same = [encode_qoi(before)] * 2
    assert _changed(harness, same[0], same[1], size, flags) == (
        _decode(harness, same[0], size, flags),
        [],
    )
    panel, area = _changed(harness, same[0], encode_qoi(after), size, flags)
    assert panel == _decode(harness, encode_qoi(after), size, flags)

    x0, y0, x1, y1 = box
    if flags[0]:
        x0, x1 = size[0] - x1, size[0] - x0
    if flags[1]:
        y0, y1 = size[1] - y1, size[1] - y0
    assert area == [x0 // 2 * 2, y0, (x1 + 1) // 2 * 2, y1]  # to the byte across


def test_refuses_broken_images(harness: Path) -> None:
    size = (801, 481)
    qoi = encode_qoi(_page(size))
    plain = (False, False, False)
    assert _decode(harness, qoi, size, plain) is not None
    assert _decode(harness, qoi[: len(qoi) // 2], size, plain) is None  # truncated
    assert _decode(harness, qoi, (800, 481), plain) is None  # another size
    assert _decode(harness, b"x" * 64, size, plain) is None  # not QOI
