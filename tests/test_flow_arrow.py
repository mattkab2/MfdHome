"""The flow arrow: a harpoon beside the line, level with its readout, clear of core and labels."""

import re
import textwrap
from pathlib import Path

import pytest

from mfdhome.conditions import AnyOf, Condition, Op
from mfdhome.config import ConfigError, Defs, load_config, load_page
from mfdhome.config.inventory import entity_uses
from mfdhome.layout import Anchor
from mfdhome.model import (
    EntityRef,
    FlowSpec,
    LineDraw,
    LineElement,
    LineTag,
    Readout,
    Status,
    snapshot_from_ha_states,
)
from mfdhome.render import render_element
from mfdhome.symbols.line import Flow, line
from mfdhome.themes import LCD
from tests.support import ha_state

ACTIVE = Status.ACTIVE
FLAT = ((0.0, 0.0), (100.0, 0.0))


def head(body: str) -> str:
    """The arrowhead's points attribute."""
    match = re.search(r'<polygon points="([^"]+)"', body)
    assert match is not None
    return match.group(1)


def points(body: str) -> list[tuple[float, float]]:
    pairs = (p.split(",") for p in head(body).split())
    return [(float(x), float(y)) for x, y in pairs]


def test_harpoon_beside_a_cased_line() -> None:
    # Pipe 10 wide: a 2 wide shaft and a head set 4 off the wall, below the line.
    body = line(FLAT, ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.CASED).body
    assert head(body) == "65,9 51,9 51,17"  # tip downstream, barb flaring outward
    assert '<line x1="35" y1="10" x2="51" y2="10"' in body and 'stroke-width="2"' in body
    reverse = line(FLAT, ACTIVE, Flow.REVERSE, LCD, draw=LineDraw.CASED).body
    assert head(reverse) == "35,9 49,9 49,17"  # same side, pointing back


def test_never_touches_the_pipe() -> None:
    for draw in (LineDraw.CASED, LineDraw.PLAIN):
        parts = line(FLAT, ACTIVE, Flow.FORWARD, LCD, draw=draw)
        assert min(y for _, y in points(parts.body)) > parts.half_width


def test_sides_by_default_and_away_from_labels() -> None:
    vertical = line(((0.0, 0.0), (0.0, 100.0)), ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.CASED).body
    assert all(x < 0 for x, _ in points(vertical))  # left of vertical lines
    above = line(FLAT, ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.CASED, arrow_avoid=(0.0, 1.0)).body
    assert all(y < 0 for _, y in points(above))  # labels below: arrow above


def test_level_with_the_readout_but_never_round_a_bend() -> None:
    bent = ((0.0, 0.0), (200.0, 0.0), (200.0, 100.0))

    def tip(at: float) -> tuple[float, float]:
        return points(line(bent, ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.CASED, arrow_at=at).body)[
            0
        ]

    assert tip(0.1) == (45, 9)  # centered at 30, a tenth of the way
    assert tip(0.0) == (39, 9)  # slid in from the start (half the arrow plus clearance)
    assert tip(0.66) == (191, 9)  # slid back from the bend at 200
    # Too close to the end of a short leg: the middle of the longest leg instead.
    short = ((0.0, 0.0), (200.0, 0.0), (200.0, 20.0))
    assert points(line(short, ACTIVE, Flow.FORWARD, LCD, draw=LineDraw.CASED, arrow_at=0.99).body)[
        0
    ] == (
        115,
        9,
    )


def test_no_arrow_without_flow() -> None:
    assert "<polygon" not in line(FLAT, ACTIVE, None, LCD, draw=LineDraw.CASED).body


def test_rendered_line_follows_its_first_readout() -> None:
    state = snapshot_from_ha_states([ha_state("sensor.p", "500")])

    def rendered(readout: Readout) -> list[tuple[float, float]]:
        element = LineElement(
            "l",
            ((0.0, 0.0), (200.0, 0.0)),
            bind={"rate": EntityRef("sensor.p")},
            flow=FlowSpec("rate", 10),
            readouts=(readout,),
        )
        return points(render_element(element, state, LCD))

    assert rendered(Readout("rate", along=0.2))[0] == (55, 9)  # below, under the readout
    assert rendered(Readout("rate", along=0.2, anchor=Anchor.BOTTOM_CENTER))[0] == (55, -9)


def test_default_threshold_shows_any_nonzero_rate() -> None:
    def svg(rate: str) -> str:
        element = LineElement(
            "water",
            ((0.0, 0.0), (200.0, 0.0)),
            bind={"rate": EntityRef("sensor.water_flow")},
            flow=FlowSpec(),  # what 'flow: true' gives
        )
        return render_element(
            element, snapshot_from_ha_states([ha_state("sensor.water_flow", rate)]), LCD
        )

    assert "<polygon" in svg("2.5")  # 2.5 gal/min flows
    assert "<polygon" in svg("-0.5")  # so does a small reverse flow
    assert "<polygon" not in svg("0")


class TestConditionFlow:
    """Flow from a condition, for lines with nothing to measure (ducts, gas, irrigation)."""

    def duct(self, action: str, reverse: bool = False) -> str:
        running = AnyOf.single(
            Condition(EntityRef("climate.main", "hvac_action"), Op.IN, ("heating", "cooling"))
        )
        element = LineElement(
            "duct", ((0.0, 0.0), (200.0, 0.0)), flow=FlowSpec(when=running, reverse=reverse)
        )
        state = snapshot_from_ha_states([ha_state("climate.main", "heat", hvac_action=action)])
        return render_element(element, state, LCD)

    def test_flows_while_the_condition_holds(self) -> None:
        assert "<polygon" in self.duct("heating")
        assert "<polygon" not in self.duct("idle")
        assert f'stroke="{LCD.color(Status.ACTIVE)}"' in self.duct("cooling")  # solid core

    def test_reverse(self) -> None:
        forward, backward = points(self.duct("heating")), points(self.duct("heating", True))
        assert forward[0][0] > forward[1][0] and backward[0][0] < backward[1][0]

    def test_arrow_avoids_a_service_tag(self) -> None:
        state = snapshot_from_ha_states([ha_state("sensor.p", "5")])
        element = LineElement(
            "gas",
            ((0.0, 0.0), (200.0, 0.0)),
            bind={"rate": EntityRef("sensor.p")},
            flow=FlowSpec(),
            tag=LineTag("GAS", 0.25),
        )
        tip_x = points(render_element(element, state, LCD))[0][0]
        assert tip_x > 150  # in the other half from the tag at a quarter


def test_condition_flow_config(tmp_path: Path) -> None:
    page = tmp_path / "p.yaml"
    body = textwrap.dedent(
        """\
        page: p
        title: P
        canvas: {width: 100, height: 100}
        elements:
          - id: duct
            type: line
            from: [0, 0]
            to: [10, 0]
            flow:
              when: [{entity: climate.main, attribute: hvac_action, eq: heating}]
              reverse: true
        """
    )
    page.write_text(body)
    [duct] = load_page(page, Defs()).elements
    assert isinstance(duct, LineElement) and duct.flow is not None
    assert duct.flow.when is not None and duct.flow.reverse
    page.write_text(body.replace("reverse: true", "threshold: 5"))
    with pytest.raises(ConfigError, match="flow from a condition has no 'from' or 'threshold'"):
        load_page(page, Defs())


class TestGate:
    """A gate stops flow from a rate while it fails: a feeder with its relay open
    shows no flow, whatever an averaged or lagging reading says."""

    def feeder(self, rate: str, grid: str) -> str:
        connected = AnyOf.single(Condition(EntityRef("sensor.grid_status"), Op.EQ, "NORMAL"))
        element = LineElement(
            "grid",
            ((0.0, 0.0), (200.0, 0.0)),
            bind={"rate": EntityRef("sensor.grid_power")},
            flow=FlowSpec(threshold=10, gate=connected),
        )
        state = snapshot_from_ha_states(
            [ha_state("sensor.grid_power", rate), ha_state("sensor.grid_status", grid)]
        )
        return render_element(element, state, LCD)

    def test_flows_from_its_rate_while_the_gate_holds(self) -> None:
        assert "<polygon" in self.feeder("250", "NORMAL")
        assert "<polygon" not in self.feeder("5", "NORMAL")  # under the threshold
        backward, forward = (
            points(self.feeder("-250", "NORMAL")),
            points(self.feeder("250", "NORMAL")),
        )
        assert (forward[0][0] > forward[1][0]) != (backward[0][0] > backward[1][0])

    def test_no_flow_while_the_gate_fails(self) -> None:
        shut = self.feeder("250", "OFF")
        assert "<polygon" not in shut
        assert f'stroke="{LCD.color(Status.ACTIVE)}"' not in shut  # no solid core either
        assert "<polygon" not in self.feeder("250", "unavailable")

    def test_config(self, tmp_path: Path) -> None:
        page = tmp_path / "p.yaml"
        body = textwrap.dedent(
            """\
            page: p
            title: P
            canvas: {width: 100, height: 100}
            elements:
              - id: grid
                type: line
                from: [0, 0]
                to: [10, 0]
                bind: {rate: sensor.grid_power}
                flow:
                  threshold: 10
                  while: [{entity: sensor.grid_status, eq: NORMAL}]
            """
        )
        page.write_text(body)
        [grid] = load_page(page, Defs()).elements
        assert isinstance(grid, LineElement) and grid.flow is not None
        assert grid.flow.gate is not None and grid.flow.when is None
        (tmp_path / "pages").mkdir()
        (tmp_path / "pages" / "p.yaml").write_text(body)
        uses = entity_uses(load_config(tmp_path))  # 'mfdhome check' sees the gate's entity
        assert uses["sensor.grid_status"] == ["p:grid"]
        page.write_text(body.replace("threshold: 10", "when: [{entity: sensor.a, eq: 'on'}]"))
        with pytest.raises(ConfigError, match="'while' gates flow from a rate"):
            load_page(page, Defs())


class TestTwoWay:
    """A two-way line (download and upload): one harpoon per direction, one per side."""

    def link(
        self, rx: str, tx: str, reverse: bool = False, readouts: tuple[Readout, ...] = ()
    ) -> str:
        element = LineElement(
            "uplink",
            ((0.0, 0.0), (200.0, 0.0)),
            bind={"rate": EntityRef("sensor.rx"), "rate_back": EntityRef("sensor.tx")},
            flow=FlowSpec(threshold=1, reverse=reverse, back="rate_back"),
            readouts=readouts
            or (Readout("rate", format="data_rate"), Readout("rate_back", format="data_rate")),
        )
        state = snapshot_from_ha_states([ha_state("sensor.rx", rx), ha_state("sensor.tx", tx)])
        return render_element(element, state, LCD)

    def harpoons(self, svg: str) -> list[tuple[str, str]]:
        """(side, direction) of each harpoon: above/below, and which way its tip points."""
        out = []
        for match in re.finditer(r'<polygon points="([^"]+)"', svg):
            (tx, ty), (bx, _), _ = (tuple(map(float, p.split(","))) for p in match[1].split())
            out.append(("above" if ty < 0 else "below", "forward" if tx > bx else "back"))
        return out

    def test_download_above_upload_below(self) -> None:
        assert self.harpoons(self.link("412", "38")) == [("above", "forward"), ("below", "back")]

    def test_each_direction_on_its_own(self) -> None:
        assert self.harpoons(self.link("412", "0.5")) == [("above", "forward")]  # under threshold
        upload = self.link("0", "38")
        assert self.harpoons(upload) == [("below", "back")]
        assert f'stroke="{LCD.color(Status.ACTIVE)}"' in upload  # solid core: something flows
        assert self.harpoons(self.link("0", "0")) == []
        assert self.harpoons(self.link("-412", "0")) == [("above", "forward")]  # a magnitude

    def test_reverse_swaps_the_directions(self) -> None:
        assert self.harpoons(self.link("412", "38", reverse=True)) == [
            ("above", "back"),
            ("below", "forward"),
        ]

    def test_readouts_sit_outside_their_harpoons(self) -> None:
        svg = self.link("412", "38")
        texts = dict(
            (text, float(y))
            for y, text in re.findall(r'<text x="[^"]+" y="([^"]+)"[^>]*>([^<]+)<', svg)
        )
        reach = 5 + 10 * (0.4 + 0.8)  # half the pipe, plus the harpoon's gap and barb
        assert texts["412 Mb/s"] < -reach and texts["38 Mb/s"] > reach

    def test_an_upload_readout_first_still_puts_download_above(self) -> None:
        readouts = (Readout("rate_back", format="data_rate"), Readout("rate", format="data_rate"))
        svg = self.link("412", "38", readouts=readouts)
        assert self.harpoons(svg) == [("above", "forward"), ("below", "back")]

    def test_readouts_with_flow_show_only_with_their_arrow(self) -> None:
        readouts = (
            Readout("rate", format="data_rate", with_flow=True),
            Readout("rate_back", format="data_rate", with_flow=True),
        )
        both = self.link("412", "38", readouts=readouts)
        assert ">412 Mb/s<" in both and ">38 Mb/s<" in both
        download = self.link("412", "0.5", readouts=readouts)  # upload under the threshold
        assert ">412 Mb/s<" in download and "kb/s<" not in download
        assert "<text" not in self.link("0.5", "0.5", readouts=readouts)
        # the arrows keep their sides, shown or not
        assert self.harpoons(self.link("0", "38", readouts=readouts)) == [("below", "back")]

    def test_with_flow_config(self, tmp_path: Path) -> None:
        page = tmp_path / "p.yaml"
        body = textwrap.dedent(
            """\
            page: p
            title: P
            canvas: {width: 100, height: 100}
            elements:
              - id: link
                type: line
                from: [0, 0]
                to: [10, 0]
                bind: {rate: sensor.rx}
                flow: {threshold: 1}
                readouts: [{value: rate, with_flow: true}]
              - id: meter
                type: electric_meter
                at: [50, 50]
                bind: {power: sensor.p}
                readouts: [{value: power, with_flow: true}]
            """
        )
        page.write_text(body)
        with pytest.raises(ConfigError) as info:
            load_page(page, Defs())
        assert [i.message for i in info.value.issues] == ["'with_flow' applies to line readouts"]
        page.write_text(body.replace("    flow: {threshold: 1}\n", ""))
        with pytest.raises(ConfigError, match="'with_flow' needs a line with 'flow'"):
            load_page(page, Defs())

    def test_config(self, tmp_path: Path) -> None:
        page = tmp_path / "p.yaml"
        body = textwrap.dedent(
            """\
            page: p
            title: P
            canvas: {width: 100, height: 100}
            elements:
              - id: uplink
                type: line
                from: [0, 0]
                to: [10, 0]
                bind: {rate: sensor.rx, rate_back: sensor.tx}
                flow: {threshold: 1}
            """
        )
        page.write_text(body)
        [uplink] = load_page(page, Defs()).elements
        assert isinstance(uplink, LineElement) and uplink.flow is not None
        assert uplink.flow.back == "rate_back"
        page.write_text(body.replace("{threshold: 1}", "{when: [{entity: sensor.x, eq: on}]}"))
        with pytest.raises(ConfigError, match=r"a condition can't drive a two-way line"):
            load_page(page, Defs())


class TestArrowOption:
    """``flow: {arrow: false}`` drops the harpoon; ``arrow: {along: f}`` places it."""

    STATE = snapshot_from_ha_states([ha_state("sensor.p", "500"), ha_state("sensor.q", "300")])

    def render(self, flow: FlowSpec, back: bool = False) -> str:
        bind = {"rate": EntityRef("sensor.p")}
        if back:
            bind["rate_back"] = EntityRef("sensor.q")
        element = LineElement(
            "l",
            ((0.0, 0.0), (200.0, 0.0)),
            bind=bind,
            flow=flow,
            readouts=(Readout("rate", along=0.2),),
        )
        return render_element(element, self.STATE, LCD)

    def test_off_keeps_the_core_and_readouts(self) -> None:
        svg = self.render(FlowSpec(arrow=False))
        assert "<polygon" not in svg and "<line" not in svg  # no head, no shaft
        assert f'stroke="{LCD.color(ACTIVE)}" stroke-width="4"' in svg  # the core flows
        assert ">500<" in svg
        assert self.text_at(svg) == self.text_at(self.render(FlowSpec()))

    def test_off_drops_both_harpoons_of_a_two_way_line(self) -> None:
        both = self.render(FlowSpec(back="rate_back"), back=True)
        assert both.count("<polygon") == 2
        none = self.render(FlowSpec(back="rate_back", arrow=False), back=True)
        assert "<polygon" not in none
        assert self.text_at(none) == self.text_at(both)

    def test_along_places_it_and_leaves_readouts_where_they_were(self) -> None:
        placed = self.render(FlowSpec(along=0.8))
        assert points(placed)[0] == (175, 9)  # centered at 160, 30 long: tip at 175
        assert self.text_at(placed) == self.text_at(self.render(FlowSpec()))

    def test_along_never_wraps_a_bend(self) -> None:
        element = LineElement(
            "l",
            ((0.0, 0.0), (100.0, 0.0), (100.0, 100.0)),
            bind={"rate": EntityRef("sensor.p")},
            flow=FlowSpec(along=0.49),
        )
        tip_x = points(render_element(element, self.STATE, LCD))[0][0]
        assert tip_x <= 100 - LCD.casing_width / 2  # slid back along the first leg

    @staticmethod
    def text_at(svg: str) -> list[str]:
        return re.findall(r'<text x="([-\d.]+)" y="([-\d.]+)"', svg)


def test_yaml_arrow_forms(tmp_path: Path) -> None:
    path = tmp_path / "p.yaml"
    path.write_text(
        textwrap.dedent(
            """\
            page: p
            title: P
            canvas: {width: 400, height: 200}
            elements:
              - {id: a, type: line, from: [0, 0], to: [100, 0], flow: {arrow: false, when: []}}
              - {id: b, type: line, from: [0, 50], to: [100, 50], bind: {rate: sensor.p},
                 flow: {arrow: {along: 0.8}}}
              - {id: c, type: line, from: [0, 90], to: [100, 90], bind: {rate: sensor.p},
                 flow: {arrow: {along: 1.5}}}
            """
        )
    )
    with pytest.raises(ConfigError) as info:
        load_page(path)
    assert [str(i.loc) for i in info.value.issues] == ["elements[2].flow.arrow.along"]
    path.write_text(path.read_text().rsplit("  - {id: c", 1)[0])
    lines = {e.id: e for e in load_page(path).elements if isinstance(e, LineElement)}
    assert lines["a"].flow is not None and not lines["a"].flow.arrow
    assert lines["b"].flow is not None and lines["b"].flow.along == 0.8
