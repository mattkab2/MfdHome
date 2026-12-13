"""``mfdhome record``: a scenario played to each display's frames and a GIF."""

from datetime import timedelta
from pathlib import Path

import pytest
from PIL import Image

from mfdhome.cli import main
from mfdhome.config import load_config
from mfdhome.config.load import load_scenario
from mfdhome.record import Frame, durations, frames, write
from mfdhome.render.panels import PANELS
from mfdhome.sources.scenario import with_action
from tests.support import T0, image_colors

EXAMPLES = Path(__file__).parent.parent / "examples"
CONFIG = load_config(EXAMPLES / "config")
DEMO = EXAMPLES / "demo" / "demo.yaml"


def test_a_frame_per_change_in_the_panels_palette() -> None:
    story = with_action(load_scenario(DEMO), "leak_story")
    shots = frames(CONFIG, story, T0, ["workshop", "main_floor"])
    workshop, panel = shots["workshop"], shots["main_floor"]
    assert 4 <= len(workshop) <= 10  # the quiet house, then each step that shows
    assert workshop[0].at == timedelta(0) and workshop[0].image.size == (1280, 800)
    assert workshop[0].image.mode == "RGB"
    assert panel[-1].image.size == (1872, 1404) and panel[-1].image.mode == "P"
    palette = {f"#{r:02x}{g:02x}{b:02x}" for r, g, b in PANELS["gray16"].rgb()}
    assert image_colors(panel[-1].image) <= palette
    assert [f.at for f in workshop] == sorted({f.at for f in workshop})  # no repeats


def test_durations_follow_scenario_time_within_limits() -> None:
    image = Image.new("RGB", (1, 1))
    at = [timedelta(0), timedelta(seconds=8), timedelta(minutes=4), timedelta(hours=3)]
    shots = [Frame(t, image) for t in at]
    assert durations(shots) == [2500, 3866, 5000, 5000]  # 3m52s: 3.87 s


def test_write_numbered_pngs_and_a_gif(tmp_path: Path) -> None:
    shots = [
        Frame(timedelta(minutes=i), Image.new("RGB", (4, 3), (i * 80, 0, 0))) for i in range(3)
    ]
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "0009.png").write_bytes(b"old")
    write(shots, tmp_path / "d", tmp_path / "d.gif")
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == [
        "0001.png",
        "0002.png",
        "0003.png",
    ]
    gif = Image.open(tmp_path / "d.gif")
    assert gif.n_frames == 3 and gif.info["loop"] == 0


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "rec"
    args = ["record", str(EXAMPLES / "config"), str(DEMO), "--action", "door_open"]
    assert main([*args, "--display", "workshop", "-o", str(out)]) == 0
    assert (out / "workshop.gif").is_file() and not (out / "main_floor").exists()
    assert "workshop.gif:" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="no action 'nope'; expected: grid_story"):
        main(["record", str(EXAMPLES / "config"), str(DEMO), "--action", "nope"])
    with pytest.raises(SystemExit, match="no display tv"):
        main([*args, "--display", "tv"])


def test_simulate_an_action(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["simulate", str(EXAMPLES / "config"), str(DEMO), "--action", "door_open"]
    assert main(args) == 0
    assert "RAISED    ADVISORY front_door_open" in capsys.readouterr().out


def test_with_action_plays_after_the_steps() -> None:
    demo = load_scenario(DEMO)
    pressed = with_action(demo, "door_open")
    assert [s.at for s in pressed.steps] == [timedelta(seconds=1), timedelta(seconds=3)]
