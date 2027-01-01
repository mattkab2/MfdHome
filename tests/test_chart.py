"""Strip charts: recordings, an alert replayed over them, and the drawing."""

import json
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import pytest
from aiohttp import ClientSession
from aiohttp.test_utils import TestServer
from PIL import Image
from syrupy.assertion import SnapshotAssertion

from mfdhome.cli import main
from mfdhome.config import Config, load_config
from mfdhome.config.inventory import history_needs
from mfdhome.mfd.history import AlertEvent, EventKind
from mfdhome.mfd.strips import strips
from mfdhome.model.alert import Severity
from mfdhome.model.recording import Recording
from mfdhome.model.state import EntityState
from mfdhome.render.chart import Chart, chart_document, chart_window, draw_chart, thin
from mfdhome.replay import Replay, replay
from mfdhome.sources.ha import HomeAssistant
from mfdhome.sources.recording import changes_from_ha, load_recording, to_json
from mfdhome.themes import EINK_COLOR, EINK_GRAY, EINK_MONO, LCD, MIRROR, Target, Theme
from tests.fake_ha import TOKEN, FakeHA
from tests.support import FIXTURES, image_colors

type ServerFactory = Callable[[Any], Awaitable[TestServer]]
#: minute -> state, or (state, attributes).
type Script = dict[float, str | tuple[str, dict[str, Any]]]

CHART_CONFIG = FIXTURES / "chart"
T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
TABLET = Target("tablet", 1000, 600)


@cache
def config() -> Config:
    return load_config(CHART_CONFIG)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def recorded(minutes: float, **entities: Script) -> Recording:
    """``minutes`` of history from ``T0``; ``sensor__x`` names ``sensor.x``."""
    changes = {}
    for name, script in entities.items():
        rows = []
        for minute, value in script.items():
            state, attributes = (value, {}) if isinstance(value, str) else value
            rows.append((at(minute), EntityState(state, attributes, at(minute))))
        changes[name.replace("__", ".", 1)] = tuple(rows)
    return Recording(T0, at(minutes), changes)


def played(alert: str, recording: Recording) -> Replay:
    return replay(config(), config().alerts.by_id()[alert], recording)


def timeline(result: Replay) -> list[tuple[str, float]]:
    return [(e.kind.value, (e.at - T0).total_seconds() / 60) for e in result.events]


def draw(
    alert: str,
    recording: Recording,
    theme: Theme = LCD,
    window: tuple[float, float] | None = None,
    size: tuple[float, float] = (1000, 600),
    events: tuple[AlertEvent, ...] = (),
    page: int = 0,
) -> str:
    definition = config().alerts.by_id()[alert]
    result = replay(config(), definition, recording)
    start, end = (at(m) for m in window) if window else (recording.start, recording.end)
    chart = Chart(
        definition,
        strips(definition, config().defs.held),
        result.recording,
        start,
        end,
        tuple(sorted([*result.events, *events], key=lambda e: e.at)),
        result.waits,
        result.before,
        tz=UTC,
    )
    drawing = draw_chart(chart, theme, size, 48, page)
    return chart_document(drawing, definition, theme, TABLET, size)


def texts(drawing: str) -> list[str]:
    root = ElementTree.fromstring(drawing)
    return [e.text or "" for e in root.iter("{http://www.w3.org/2000/svg}text")]


def polylines(drawing: str) -> list[list[tuple[float, float]]]:
    found = re.findall(r'<polyline points="([^"]+)"', drawing)
    return [[(float(x), float(y)) for x, y in (p.split(",") for p in f.split())] for f in found]


FREEZER = {"unit_of_measurement": "°F", "friendly_name": "Garage freezer"}


def freezer() -> Recording:
    """A door left ajar: caution, warning, a dropout, and recovery."""
    readings = [0, 2, 1, 6, 12, 17, 18, 20, 22, 24, 27, 29, 28, 24, 18, 12, 9, 7, 3, 1, 0, 1]
    script: Script = {m * 10.0: (str(v), FREEZER) for m, v in enumerate(readings)}
    script[152] = ("unavailable", FREEZER)
    script[168] = ("11", FREEZER)
    return recorded(
        240,
        sensor__freezer=dict(sorted(script.items())),
        switch__freezer={0: "on", 215: "off", 218: "on"},
    )


class TestReplay:
    def test_levels_holds_and_clear(self) -> None:
        result = played("freezer", freezer())
        # Over 15 at 50, over 25 at 100, below 8 at 170; each held for 10 minutes.
        assert timeline(result) == [("raised", 60), ("escalated", 110), ("cleared", 180)]
        assert [(e.severity or Severity.CAUTION).value for e in result.events[:2]] == [
            "caution",
            "warning",
        ]
        assert result.waits == ((at(50), at(60)), (at(100), at(110)))

    def test_escalation_over_time_and_a_link_that_freezes(self) -> None:
        door: Script = {0: "off", 10: "on", 100: "off"}
        # Open for 55 minutes at 70; the hold applies to the escalation too.
        up = played("door", recorded(120, binary_sensor__door=door, sensor__radio={0: "ready"}))
        assert timeline(up) == [("raised", 15), ("escalated", 75), ("cleared", 105)]
        down = played("door", recorded(120, binary_sensor__door=door, sensor__radio={0: "dead"}))
        assert timeline(down) == []

    def test_raised_before_the_recording(self) -> None:
        door: Script = {0: "on", 20: "off"}
        result = played("door", recorded(60, binary_sensor__door=door, sensor__radio={0: "ready"}))
        assert result.before is Severity.ADVISORY
        assert timeline(result) == [("cleared", 25)]

    def test_each_raise_starts_afresh(self) -> None:
        temps: Script = {0: "0", 10: "30", 40: "0", 60: "20", 90: "0"}
        result = played("freezer", recorded(120, sensor__freezer=temps, switch__freezer={0: "on"}))
        severities = [e.severity for e in result.events if e.kind is EventKind.RAISED]
        assert severities == [Severity.WARNING, None]  # the second only a caution

    def test_a_hold_still_running_at_the_end(self) -> None:
        door: Script = {0: "off", 10: "on"}
        result = played("door", recorded(12, binary_sensor__door=door, sensor__radio={0: "ready"}))
        assert result.waits == ((at(10), at(12)),)

    def test_values_are_as_the_alert_read_them(self) -> None:
        rate: Script = {0: "50", 1: "0", 1.5: "50", 3: "0"}
        result = played("rate", recorded(10, sensor__rate=rate))
        states = [s.state for _, s in result.recording.changes["sensor.rate"]]
        assert states == ["50", "0"]  # the first zero was bridged
        # A quiet meter goes stale, unless another of its group still reports.
        load: Script = {0: "5"}
        assert timeline(played("load", recorded(10, sensor__load=load))) == [("raised", 5.5)]
        grid: Script = {m: str(m) for m in range(10)}
        assert not played("load", recorded(10, sensor__load=load, sensor__grid=grid)).events

    def test_held_condition_reads_the_entity_it_waits_on(self) -> None:
        main_: Script = {
            0: ("heat", {"hvac_action": "idle"}),
            10: ("heat", {"hvac_action": "heating"}),
        }
        result = played("blower", recorded(20, climate__main=main_, sensor__airflow={0: "0"}))
        assert timeline(result) == [("raised", 10.5)]
        found = strips(config().alerts.by_id()["blower"], config().defs.held)
        assert [s.ref.entity_id for s in found] == ["climate.main", "sensor.airflow"]


class TestStrips:
    def test_a_followed_value_is_a_limit_not_a_strip(self) -> None:
        found = strips(config().alerts.by_id()["not_heating"], {})
        assert [s.ref.attribute for s in found] == ["current_temperature", None]

    def test_clear_has_no_severity(self) -> None:
        number, _state = strips(config().alerts.by_id()["freezer"], {})
        assert [t.severity for t in number.tests] == [Severity.CAUTION, Severity.WARNING, None]

    def test_history_needs_attributes_links_and_stale_groups(self) -> None:
        by_id = config().alerts.by_id()
        assert history_needs(config(), by_id["not_heating"]) == {
            "climate.main": frozenset({"current_temperature", "temperature"})
        }
        assert set(history_needs(config(), by_id["door"])) == {"binary_sensor.door", "sensor.radio"}
        assert set(history_needs(config(), by_id["load"])) == {"sensor.load", "sensor.grid"}


def event(kind: EventKind, minute: float) -> AlertEvent:
    return AlertEvent(at(minute), kind, "door")


class TestWindow:
    SPAN = timedelta(hours=1)

    def test_active_or_never_raised_ends_now(self) -> None:
        for events in ([], [event(EventKind.RAISED, 10)]):
            assert chart_window(events, None, at(600), self.SPAN) == (at(540), at(600))

    def test_cleared_is_centered_on_its_last_raise(self) -> None:
        events = [event(EventKind.RAISED, 300), event(EventKind.CLEARED, 310)]
        assert chart_window(events, None, at(600), self.SPAN) == (at(270), at(330))
        # A recent one doesn't reach into the future.
        assert chart_window(events, None, at(315), self.SPAN) == (at(255), at(315))

    def test_raised_before_the_recording_is_centered_on_its_end(self) -> None:
        events = [event(EventKind.CLEARED, 100)]
        window = chart_window(events, Severity.ADVISORY, at(600), self.SPAN)
        assert window == (at(70), at(130))


class TestThin:
    def test_a_spike_stays(self) -> None:
        points = [(i / 100, 5.0) for i in range(1000)]
        points[555] = (5.55, 99.0)
        kept = thin(points)
        assert len(kept) <= 40
        assert points[555] in kept
        assert kept == sorted(kept)
        assert (kept[0], kept[-1]) == (points[0], points[-1])

    def test_few_points_are_untouched(self) -> None:
        points = [(0.0, 1.0), (5.0, 2.0), (9.0, 0.0)]
        assert thin(points) == points


@pytest.mark.parametrize(
    "theme", [LCD, MIRROR, EINK_MONO, EINK_GRAY, EINK_COLOR], ids=lambda t: t.name
)
def test_freezer_chart(theme: Theme, svg_snapshot: SnapshotAssertion) -> None:
    ack = AlertEvent(at(130), EventKind.ACKED, "freezer", "tablet", severity=Severity.WARNING)
    drawing = draw("freezer", freezer(), theme, events=(ack,))
    assert drawing == svg_snapshot
    used = {c.lower() for c in re.findall(r"#[0-9a-fA-F]{6}", drawing)}
    assert used <= {c.lower() for c in theme.palette()}


def heating() -> Recording:
    def main_(now: float, target: float, mode: str = "heat") -> tuple[str, dict[str, Any]]:
        return mode, {"current_temperature": now, "temperature": target}

    script: Script = {0: main_(66, 68), 60: main_(66, 62), 90: main_(64, 62)}
    script |= {180: main_(63, 68), 200: main_(64, 68), 230: main_(66, 68)}
    return recorded(300, climate__main=script)


def test_followed_limit_chart(svg_snapshot: SnapshotAssertion) -> None:
    drawing = draw("not_heating", heating())
    assert "CAUTION < 65" in texts(drawing)
    assert drawing == svg_snapshot


def test_age_chart(svg_snapshot: SnapshotAssertion) -> None:
    seen: Script = {m: at(m).isoformat() for m in (0, 60, 100, 290)}
    drawing = draw("sensor_quiet", recorded(300, sensor__last_seen=seen))
    assert {"CAUTION > 2h", "10m AGO"} <= set(texts(drawing))
    assert drawing == svg_snapshot


class TestDrawing:
    def test_no_data_at_all(self) -> None:
        for alert in config().alerts.by_id():
            drawing = draw(alert, recorded(60))
            assert "NO DATA" in " ".join(texts(drawing))
            assert not re.search(r'[", ]nan', drawing)

    def test_a_gap_breaks_the_trace(self) -> None:
        load: Script = {m: str(m % 7) for m in range(60) if not 20 <= m < 40}
        load[20] = "unavailable"
        drawing = draw("load", recorded(60, sensor__load=dict(sorted(load.items()))))
        before, after = polylines(drawing)
        assert before[-1][0] < after[0][0] - 100
        assert "NO DATA" in texts(drawing)

    def test_time_outside_the_recording(self) -> None:
        load: Script = {m: str(m % 7) for m in range(60)}
        drawing = draw("load", recorded(60, sensor__load=load), window=(-60, 120))
        ((first, _), *_, (last, _)) = polylines(drawing)[0]
        width = last - first
        plot = 1000 - 2 * 16 - 100 - 190
        assert width == pytest.approx(plot / 3, abs=1)  # only what was recorded
        assert "NO DATA" in texts(drawing)  # before it, not after it

    def test_constant_and_extreme_values(self) -> None:
        for value in ("0", "-5000", "1e12", "0.0001"):
            drawing = draw("blower", recorded(60, sensor__airflow={0: value}))
            ys = [y for line in polylines(drawing) for _, y in line]
            assert ys and all(0 <= y <= 600 for y in ys)

    def test_strips_that_dont_fit_go_on_another_page(self) -> None:
        first, second, past = (
            texts(draw("freezer", freezer(), size=(1000, 220), page=n)) for n in (0, 1, 5)
        )
        assert any(t.startswith("PAGE 1/2") for t in first)
        assert "GARAGE FREEZER" in first and "SWITCH.FREEZER" not in first
        assert "GARAGE FREEZER" not in second and "SWITCH.FREEZER" in second
        assert past == second

    def test_limits_close_together_have_separate_texts(self) -> None:
        drawing = draw("rate", recorded(60, sensor__rate={0: "95", 30: "9000"}))
        root = ElementTree.fromstring(drawing)
        ys = [
            float(e.attrib["y"])
            for e in root.iter("{http://www.w3.org/2000/svg}text")
            if (e.text or "").startswith("ADVISORY ")
        ]
        assert len(ys) == 3
        assert all(b - a >= 12 for a, b in zip(sorted(ys), sorted(ys)[1:], strict=False))

    def test_never_raised(self) -> None:
        assert "NOT RAISED" in texts(draw("rate", recorded(60, sensor__rate={0: "50"})))


class TestFiles:
    def test_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "h.json"
        path.write_text(json.dumps(to_json(heating())))
        assert load_recording(path) == heating()

    @pytest.mark.parametrize("text", ["[]", "{}", "nonsense", '{"entities": {"a.b": 1}}'])
    def test_not_a_history_file(self, tmp_path: Path, text: str) -> None:
        path = tmp_path / "h.json"
        path.write_text(text)
        with pytest.raises(ValueError, match="not a history file"):
            load_recording(path)

    def test_from_home_assistant(self) -> None:
        rows: list[dict[str, Any]] = [
            {"s": "heat", "a": {"temperature": 68, "secret": 1}, "lu": T0.timestamp() - 50},
            {"s": "off", "a": {"temperature": 60}, "lu": T0.timestamp() + 60},
            {"s": "bad"},
        ]
        now = {"friendly_name": "Main", "min_temp": 7}
        first, second = changes_from_ha(rows, now, {"temperature"}, T0)
        assert first == (T0, EntityState("heat", {"friendly_name": "Main", "temperature": 68}, T0))
        assert second[0] == at(1)


async def test_history_is_fetched_from_home_assistant(aiohttp_server: ServerFactory) -> None:
    states = [
        {"entity_id": "sensor.load", "state": "2", "attributes": {"unit_of_measurement": "W"}}
    ]
    fake = FakeHA(states)
    fake.history = {"sensor.load": [{"s": "1", "lu": T0.timestamp()}]}
    server = await aiohttp_server(fake.app())
    async with ClientSession() as session:
        client = HomeAssistant(str(server.make_url("")), TOKEN, session)
        needs = {"sensor.load": frozenset[str](), "climate.main": frozenset({"temperature"})}
        found = await client.history_once(needs, T0, at(60))
    assert found.changes["climate.main"] == ()
    assert found.changes["sensor.load"] == (
        (T0, EntityState("1", {"unit_of_measurement": "W"}, T0)),
    )
    sent = {r["entity_ids"][0]: r["no_attributes"] for r in fake.history_requests}
    assert sent == {"sensor.load": True, "climate.main": False}


class TestCommand:
    def render(self, tmp_path: Path, *args: str) -> Path:
        history, out = tmp_path / "h.json", tmp_path / "out"
        history.write_text(json.dumps(to_json(freezer())))
        command = ["render", str(CHART_CONFIG), *args, "--history", str(history), "-o", str(out)]
        assert main(command) == 0
        return out

    def test_svg_and_panel_image(self, tmp_path: Path) -> None:
        out = self.render(tmp_path, "tablet", "--chart", "freezer", "--span", "1h")
        drawing = out.read_text()
        assert "FREEZER WARM" in texts(drawing)
        out = self.render(tmp_path, "paper", "--chart", "freezer")
        image = Image.open(out)
        assert image.size == (1000, 750)
        assert all(c[1:3] == c[3:5] == c[5:7] for c in image_colors(image))

    def test_now_shows_an_earlier_moment(self, tmp_path: Path) -> None:
        args = ("--chart", "freezer", "--now", at(55).isoformat(), "--span", "1h")
        drawing = self.render(tmp_path, "tablet", *args).read_text()
        assert any(t.startswith("HOLD") for t in texts(drawing))
        assert not any(t.startswith("RAISED") for t in texts(drawing))

    @pytest.mark.parametrize(
        ("args", "message"),
        [
            (["--chart", "freezr"], "no alert 'freezr'; try: freezer"),
            (["--chart", "freezer", "--span", "soon"], "--span: not a duration"),
            (["--chart", "freezer", "--now", "2020-01-01"], "before the history starts"),
        ],
    )
    def test_mistakes(self, tmp_path: Path, args: list[str], message: str) -> None:
        with pytest.raises(SystemExit, match=re.escape(message)):
            self.render(tmp_path, "tablet", *args)

    def test_chart_needs_a_history(self) -> None:
        with pytest.raises(SystemExit, match="--chart needs --history"):
            main(["render", str(CHART_CONFIG), "tablet", "--chart", "freezer"])
