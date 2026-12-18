"""House-wide layout and colors (``style:`` in defs.yaml), as render inputs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from mfdhome.themes.builtin import THEMES
from mfdhome.themes.theme import Theme


class ClearedMark(StrEnum):
    """Where a cleared tile's CLR goes: rotated in a column down the right side,
    or small in the top-right corner (a two-line label moving down clear of it)."""

    COLUMN = "column"
    CORNER = "corner"


@dataclass(frozen=True)
class TileStyle:
    """How a kind of tile is drawn: its ``width``, whether it shows severity
    ``dots`` (when its look has any), where its CLR mark goes, and the longest
    label line it holds (``chars``; a label may have two). Alert tiles in the
    alerts panel and in the band, and system tiles, each have one."""

    width: float = 108.0
    dots: bool = True
    cleared: ClearedMark = ClearedMark.COLUMN
    chars: int = 7


@dataclass(frozen=True)
class Style:
    """House-wide drawing choices.

    ``junctions``: a dot where three or more lines meet. ``panel_tile``,
    ``band_tile``, ``system_tile``: each kind of tile. ``gap_across`` is the
    space between the band's tiles side by side, ``gap_down`` between tiles
    one above another (band rows and panel columns). ``key_width`` and
    ``key_height`` size the soft keys; the bottom strip (keys and banner) is
    ``key_height`` tall and a system plate ``key_width`` wide. ``themes`` are
    the built-in themes, with the house's colors.
    """

    junctions: bool = True
    panel_tile: TileStyle = TileStyle()
    band_tile: TileStyle = TileStyle()
    system_tile: TileStyle = TileStyle(dots=False)
    gap_across: float = 14.0
    gap_down: float = 16.0
    key_width: float = 100.0
    key_height: float = 40.0
    themes: Mapping[str, Theme] = field(default_factory=lambda: dict(THEMES))

    @property
    def alert_chars(self) -> int:
        """The longest label line an alert's tile holds wherever it shows."""
        return min(self.panel_tile.chars, self.band_tile.chars)

    @property
    def panel_slot(self) -> float:
        """The width an alert panel's column is laid out for: its tile plus margin,
        so the frames stay clear of the tiles' rings."""
        return self.panel_tile.width + 12.0


DEFAULT_STYLE = Style()
