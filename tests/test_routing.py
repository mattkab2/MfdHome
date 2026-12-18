"""Auto-routing with at most one elbow, port directions and arrow placement."""

import textwrap
from pathlib import Path

import pytest

from mfdhome.config import ConfigError, load_page
from mfdhome.layout import Elbow, Port, route
from mfdhome.model import LineElement, Orientation, SymbolElement
from mfdhome.symbols.geometry import find_port

RIGHT, DOWN = (1.0, 0.0), (0.0, 1.0)


@pytest.mark.parametrize(
    ("start", "end", "elbow", "expected"),
    [
        (Port((0, 0), RIGHT), Port((100, 0)), None, ((0, 0), (100, 0))),  # aligned: straight
        (Port((0, 0), RIGHT), Port((100, 50)), None, ((0, 0), (100, 0), (100, 50))),
        (Port((0, 0), DOWN), Port((100, 50)), None, ((0, 0), (0, 50), (100, 50))),
        # no start direction: last leg enters the end port head-on
        (Port((0, 0)), Port((100, 50), RIGHT), None, ((0, 0), (0, 50), (100, 50))),
        (Port((0, 0)), Port((100, 50), DOWN), None, ((0, 0), (100, 0), (100, 50))),
        (Port((0, 0)), Port((100, 50)), None, ((0, 0), (100, 0), (100, 50))),  # default
        (Port((0, 0), RIGHT), Port((100, 50)), Elbow.VERTICAL_FIRST, ((0, 0), (0, 50), (100, 50))),
    ],
)
def test_route(
    start: Port, end: Port, elbow: Elbow | None, expected: tuple[tuple[float, float], ...]
) -> None:
    assert route(start, end, elbow) == expected


def test_port_directions() -> None:
    battery = SymbolElement("b", "battery", (200, 300))
    assert find_port(battery, "right") == Port((230, 300), RIGHT)
    assert find_port(battery, "bottom") == Port((200, 350), DOWN)
    assert find_port(battery, "top-left").direction is None  # corners have no direction
    vertical = SymbolElement("br", "breaker", (0, 0), orientation=Orientation.VERTICAL)
    assert find_port(vertical, "out") == Port((0, 20), DOWN)


def page(tmp_path: Path, elements: str) -> Path:
    path = tmp_path / "p.yaml"
    body = "title: P\ncanvas: {width: 1000, height: 600}\nelements:\n"
    path.write_text(body + textwrap.indent(textwrap.dedent(elements), "  "))
    return path


def test_lines_route_from_ports(tmp_path: Path) -> None:
    path = page(
        tmp_path,
        """\
        - {id: bus, type: node, at: [500, 300]}
        - {id: bat, type: battery, at: [300, 450], bind: {level: sensor.soc}}
        - {id: up, type: line, from: bat.top, to: bus}
        - {id: across, type: line, from: bat.right, to: bus}
        - {id: forced, type: line, from: bat.right, to: bus, via: [[330, 300]]}
        - {id: bent, type: line, from: bat.right, to: bus, via: [[400, 400]]}
        """,
    )
    lines = {e.id: e.points for e in load_page(path).elements if isinstance(e, LineElement)}
    assert lines["up"] == ((300, 392), (300, 300), (500, 300))  # leaves the top going up
    assert lines["across"] == ((330, 450), (500, 450), (500, 300))
    assert lines["forced"] == ((330, 450), (330, 300), (500, 300))
    assert lines["bent"] == ((330, 450), (400, 400), (500, 300))


@pytest.mark.parametrize("key", ["elbow: vertical-first", "route: straight"])
def test_route_and_elbow_are_removed(tmp_path: Path, key: str) -> None:
    path = page(tmp_path, f"- {{id: l, type: line, from: [0, 0], to: [5, 5], {key}}}\n")
    with pytest.raises(ConfigError, match="'route' and 'elbow' are removed: give the bends"):
        load_page(path)
