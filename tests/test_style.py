"""House style (0.17): tiles, keys and theme colors from ``style:`` in defs.yaml."""

import re
import shutil
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import pytest

from mfdhome.config import Config, ConfigError, load_config
from mfdhome.layout.anchors import Box
from mfdhome.model import Page, Status, TileElement
from mfdhome.model.style import DEFAULT_STYLE, ClearedMark, Style, TileStyle
from mfdhome.render.alerts import AlertView
from mfdhome.render.annunciator import alert_panel_layout, band_layout
from mfdhome.render.page import MIN_BANNER, banner_room, strip_overlaps
from mfdhome.server.runtime import Runtime
from mfdhome.sources.fixture import load_fixture
from mfdhome.symbols.geometry import element_box
from mfdhome.themes import EINK_MONO, LCD

T0 = datetime(2026, 1, 1, tzinfo=UTC)
STARTER = Path(__file__).parent.parent / "examples" / "starter"


def house(tmp_path: Path, style: str, displays: str | None = None) -> Path:
    """The starter config with ``style`` (YAML, indented under ``style:``)."""
    shutil.copytree(STARTER, tmp_path, dirs_exist_ok=True)
    defs = tmp_path / "defs.yaml"
    defs.write_text(defs.read_text() + "\nstyle:\n" + style)
    if displays is not None:
        (tmp_path / "displays.yaml").write_text(displays)
    return tmp_path


def errors(tmp_path: Path, style: str, displays: str | None = None) -> list[str]:
    with pytest.raises(ConfigError) as info:
        load_config(house(tmp_path, style, displays))
    return [f"{i.loc}: {i.message}" for i in info.value.issues]


class TestLoad:
    def test_defaults(self, tmp_path: Path) -> None:
        assert load_config(house(tmp_path, "  junctions: dot\n")).defs.style == DEFAULT_STYLE

    def test_everything(self, tmp_path: Path) -> None:
        style = load_config(
            house(
                tmp_path,
                "  tiles:\n"
                "    band: {width: 96, dots: false, clear: corner}\n"
                "    system: {width: 120}\n"
                "    chars: 6\n"
                "    gap: 12\n"
                "  keys: {width: 90, height: 48}\n"
                "  themes: {lcd: {normal: '#00FF00', background: '#101010'}}\n",
            )
        ).defs.style
        assert style.band_tile == TileStyle(96, dots=False, cleared=ClearedMark.CORNER, chars=6)
        assert style.panel_tile == TileStyle(chars=6)
        assert style.system_tile == TileStyle(120, dots=False, chars=6)
        assert (style.gap_across, style.gap_down) == (12, 12)
        assert (style.key_width, style.key_height) == (90, 48)
        lcd = style.themes["lcd"]
        assert lcd.colors[Status.NORMAL] == "#00ff00"  # lowercased
        assert lcd.background == "#101010" and lcd.colors != LCD.colors
        assert style.themes["mirror"] == DEFAULT_STYLE.themes["mirror"]

    @pytest.mark.parametrize(
        ("style", "expected"),
        [
            ("  severity_dots: false\n", "'severity_dots' is replaced by 'dots' per kind of tile"),
            ("  tiles: {band: {width: 90}}\n", "band tiles must be at least 105.2 wide"),
            ("  tiles: {chars: 9}\n", "panel tiles must be at least 124.4 wide"),
            ("  tiles: {gap: [8, 16]}\n", "tiles at least 10 apart"),
            ("  keys: {width: 125}\n", "a system plate is a key wide: at most 120"),
            ("  keys: {width: 60}\n", "keys.width"),
            ("  themes: {lcdd: {normal: '#000000'}}\n", "unknown theme 'lcdd'"),
            (
                "  themes: {lcd: {caution: '#fb4934'}}\n",
                "caution and warning are both #fb4934",
            ),
            ("  themes: {mirror: {background: '#111111'}}\n", "the mirror's background"),
            ("  themes: {lcd: {normal: green}}\n", "themes.lcd.normal"),
        ],
    )
    def test_errors(self, tmp_path: Path, style: str, expected: str) -> None:
        messages = errors(tmp_path, style)
        assert any(expected in m for m in messages), messages

    def test_narrow_tiles_without_columns(self, tmp_path: Path) -> None:
        style = "  tiles: {band: {width: 76, dots: false, clear: corner}}\n  keys: {width: 80}\n"
        assert load_config(house(tmp_path, style)).defs.style.band_tile.width == 76

    def test_labels_follow_chars(self, tmp_path: Path) -> None:
        # EXPORT (6) fits 6 characters; LOST, LOW and CRIT do too: 5 is too few.
        assert load_config(house(tmp_path, "  tiles: {chars: 6, panel: {width: 100}}\n"))
        style = "  tiles: {chars: 5, panel: {width: 100}, band: {width: 100}}\n"
        messages = errors(tmp_path, style)
        assert any("'EXPORT' doesn't fit a tile (at most 5 characters" in m for m in messages)

    def test_a_panels_check_uses_the_house_colors(self, tmp_path: Path) -> None:
        displays = (
            "displays:\n  p: {theme: eink_mono, size: [800, 480], pages: [status], panel: mono}\n"
        )
        assert load_config(house(tmp_path, "  junctions: dot\n", displays))
        messages = errors(tmp_path, "  themes: {eink_mono: {warning: '#ff0000'}}\n", displays)
        assert any("panel 'mono' cannot show theme 'eink_mono'" in m for m in messages)


def tiles_wide(svg: str) -> list[str]:
    return re.findall(r'width="([\d.]+)" height="48"', svg)


class TestRender:
    def test_the_runtime_draws_in_the_house_colors(self, tmp_path: Path) -> None:
        config = load_config(house(tmp_path, "  themes: {lcd: {normal: '#00ff00'}}\n"))
        runtime = Runtime(config)
        runtime.update(load_fixture(STARTER / "states.json"), T0)
        runtime.select("tablet", "power")
        svg = runtime.render("tablet")
        assert "#00ff00" in svg and LCD.colors[Status.NORMAL] not in svg
        assert config.theme("tablet").background == LCD.background

    def test_keys_size_the_strip_keys_banner_and_plates(self, tmp_path: Path) -> None:
        config = load_config(house(tmp_path, "  keys: {width: 110, height: 50}\n"))
        svg = Runtime(config).render("tablet")
        keys = re.search(r'<g id="controls">(.*?)</g></g></g>', svg)
        assert keys is not None
        assert re.search(r'<rect x="0" y="550" width="110" height="50"', keys.group(0))
        assert re.search(r'<rect x="890" y="550" width="110" height="50"', keys.group(0))
        plate = re.search(r'<polygon points="([\d.,\s]+)"', svg)
        assert plate is not None
        xs = [float(p.split(",")[0]) for p in plate.group(1).split()]
        assert max(xs) - min(xs) == 110

    def test_touch_zones_follow_the_band_and_panel_tiles(self) -> None:
        from mfdhome.conditions import TRUE
        from mfdhome.model import Severity
        from mfdhome.model.alert import AlertDef, System
        from mfdhome.model.page import AlertPanelElement

        alerts = tuple(
            AlertDef(f"a{i}", Severity.CAUTION, "S", f"A{i}", TRUE, short=f"A{i}") for i in range(3)
        )
        view = AlertView(alerts, {"S": System("S", "S")})
        style = Style(panel_tile=TileStyle(120), band_tile=TileStyle(96, dots=False), gap_across=20)
        band = band_layout(Box(0, 0, 1000, 64), ("S",), view, {}, style)
        xs = [t.x for t in band[0].tiles]
        assert [b - a for a, b in pairwise(xs)] == [116, 116]  # 96 + 20
        assert band[0].style.width == 96
        panel = AlertPanelElement("p", (0, 0), (1000, 400), ("S",))
        placed = alert_panel_layout(panel, view, {}, 0, style)
        assert placed[0].frame is not None
        assert placed[0].frame.right - placed[0].frame.left == 120 + 12 + 20  # slot + pads
        assert placed[0].style.width == 120

    def test_system_tiles_take_their_style(self, tmp_path: Path) -> None:
        page = tmp_path / "pages" / "status.yaml"
        house(tmp_path, "  tiles: {system: {width: 130}}\n")
        page.write_text(
            page.read_text() + "  - {id: grid, type: tile, at: [500, 300], system: GRID}\n"
        )
        config = load_config(tmp_path)
        tile = next(e for e in config.pages["status"].elements if isinstance(e, TileElement))
        box = element_box(tile)
        assert box is not None and box.right - box.left == 130
        assert "130" in tiles_wide(Runtime(config).render("tablet"))


class TestCheck:
    def test_strip_overlaps(self) -> None:
        tile = TileElement("t", (500, 570), "GRID")
        page = Page("p", "P", 1000, 600, (tile,))
        assert strip_overlaps(page) == [
            "'t' reaches into the bottom strip (below 560), under the banner and keys: move it up"
        ]
        assert strip_overlaps(Page("p", "P", 1000, 600, (TileElement("t", (500, 500), "G"),))) == []
        tall = Style(key_height=80)
        assert strip_overlaps(Page("p", "P", 1000, 600, (TileElement("t", (500, 500), "G"),)), tall)

    def test_banner_room(self) -> None:
        page = Page("p", "P", 1000, 600, ())
        assert banner_room(page, keys=True, stamped=True) == 1000 - 400 - 130
        narrow = Page("p", "P", 800, 600, ())
        assert banner_room(narrow, keys=True, stamped=True) == 800 - 400 - 130
        assert banner_room(narrow, keys=True, stamped=True, style=Style(key_width=120)) < MIN_BANNER

    def test_check_warns(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        from mfdhome.cli import main

        house(tmp_path, "  keys: {height: 80}\n")
        assert main(["check", str(tmp_path)]) == 0
        out = capsys.readouterr().out
        assert "page 'status': 'alerts' reaches into the bottom strip (below 520)" in out


def test_default_config_unchanged(tmp_path: Path) -> None:
    """No style: the same Style as before 0.17 (every snapshot is unchanged too)."""
    config: Config = load_config(STARTER)
    assert config.defs.style == DEFAULT_STYLE
    assert DEFAULT_STYLE.panel_slot == 120 and DEFAULT_STYLE.themes["eink_mono"] == EINK_MONO
