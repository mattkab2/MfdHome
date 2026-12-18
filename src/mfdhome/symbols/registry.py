"""Symbol type registry: channels, geometry and drawing for each symbol type.

The config loader validates element bindings and params against this registry,
and the renderer dispatches through it.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from functools import cache
from typing import TypeGuard

from mfdhome.conditions.values import Value
from mfdhome.layout.anchors import Box
from mfdhome.layout.path import Point
from mfdhome.layout.route import Port
from mfdhome.model.binding import Status
from mfdhome.model.page import Orientation
from mfdhome.symbols import svg
from mfdhome.symbols.battery import battery, battery_box
from mfdhome.symbols.breaker import breaker, breaker_box
from mfdhome.symbols.combiner import (
    MAX_INPUTS,
    combiner,
    combiner_box,
    input_port,
    output_port,
)
from mfdhome.symbols.equipment import (
    appliance,
    appliance_box,
    charger_box,
    charger_ports,
    ev_charger,
    generator,
    generator_box,
    humidifier,
    humidifier_box,
    humidifier_ports,
)
from mfdhome.symbols.fittings import (
    backflow_preventer,
    bfp_box,
    check_box,
    check_valve,
    prv,
    prv_box,
)
from mfdhome.symbols.floorplan import (
    TREAD,
    OpeningKind,
    alarm_panel,
    opening,
    opening_box,
    stairs,
    stairs_box,
)
from mfdhome.symbols.floorplan import panel_box as alarm_panel_box
from mfdhome.symbols.format import format_value, is_valid_format
from mfdhome.symbols.glyph import Glyph, glyph, glyph_box, glyph_ports
from mfdhome.symbols.hvac import (
    Cabinet,
    DamperState,
    air_handler,
    condenser,
    condenser_box,
    condenser_port,
    damper,
    damper_box,
    thermostat,
    thermostat_box,
)
from mfdhome.symbols.meter import meter, meter_box
from mfdhome.symbols.network import (
    access_point,
    ap_box,
    host,
    host_box,
    network_switch,
    radio,
    radio_box,
    router,
    router_box,
    router_ports,
    switch_box,
)
from mfdhome.symbols.outlet import inlet_ports, outlet, outlet_box
from mfdhome.symbols.panel import panel_box, solar_panel
from mfdhome.symbols.sensor import gauge, gauge_box, radon, radon_box, sensor, sensor_box
from mfdhome.symbols.transfer import ats_box, load_panel, panel_breaker_ports, transfer_switch
from mfdhome.symbols.transfer import panel_box as load_panel_box
from mfdhome.symbols.valve import Body, ValveState, valve, valve_box
from mfdhome.symbols.vessels import Connections, pump, pump_box, tank, tank_box, tank_ports
from mfdhome.symbols.water_heater import (
    cold_port,
    gas_port,
    heater_box,
    hot_port,
    water_heater,
)
from mfdhome.themes.theme import Theme

#: Channels accepted by line elements: ``rate``, what the line carries (power,
#: water flow, throughput, ...), numeric; ``rate_back``, what a two-way line
#: carries the other way (upload beside download), numeric; and ``state``, a
#: link's own state (a radio link's reachability), for lines with nothing to
#: measure.
LINE_CHANNELS = ("rate", "rate_back", "state")
LINE_NUMERIC = frozenset({"rate", "rate_back"})
#: The channel that makes a line two-way.
LINE_BACK = "rate_back"


def line_primary(bound: Collection[str]) -> str:
    """A line's primary channel: ``rate``, or ``state`` when only ``state`` is bound."""
    return "state" if "state" in bound and "rate" not in bound else "rate"


type PortFn = Callable[[Point, Orientation], Port]


@dataclass(frozen=True)
class SymbolInput:
    """Everything a symbol needs to draw itself, already resolved."""

    at: Point
    orientation: Orientation
    status: Status
    values: Mapping[str, Value]
    params: Mapping[str, object]
    bound: frozenset[str] = frozenset()  # channels the element binds


def _check_known(raw: Mapping[str, object], allowed: Collection[str]) -> None:
    """Reject params not in ``allowed``."""
    unknown = set(raw) - set(allowed)
    if unknown:
        raise ValueError(f"unknown parameter {sorted(unknown)[0]!r}")


def _number(value: object, low: float, high: float, whole: bool = False) -> TypeGuard[float]:
    """Whether ``value`` is a number (a whole one if ``whole``) from ``low`` to ``high``."""
    kind = int if whole else int | float
    return not isinstance(value, bool) and isinstance(value, kind) and low <= value <= high


def _no_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, ())
    return {}


def _named_ports(ports: Callable[[Point], Mapping[str, Port]]) -> dict[str, PortFn]:
    """Named ports from ``ports(at)``, a symbol's port points at ``at`` by name."""

    def port(name: str) -> PortFn:
        return lambda at, _orientation: ports(at)[name]

    return {name: port(name) for name in ports((0.0, 0.0))}


@dataclass(frozen=True, kw_only=True)
class SymbolSpec:
    """A symbol type.

    ``channels`` lists every accepted channel; ``required`` must be bound
    (default: none); ``primary`` decides the no-data state; ``numeric``
    channels (default: none) count as no data when their value is not a
    number. ``ports`` adds named connection
    points beyond the box edges and corners every symbol has; ``ports_for``
    replaces it for types whose ports depend on their (normalized) params, as
    ``box_for`` does for the box.
    ``params`` validates and normalizes type-specific settings, raising
    ``ValueError`` for bad input.
    """

    type: str
    channels: tuple[str, ...]
    required: frozenset[str] = frozenset()
    primary: str
    numeric: frozenset[str] = frozenset()
    box: Callable[[Point, Orientation], Box]
    draw: Callable[[SymbolInput, Theme], str]
    ports: Mapping[str, PortFn] = field(default_factory=lambda: {})
    params: Callable[[Mapping[str, object]], Mapping[str, object]] = field(default=_no_params)
    ports_for: Callable[[Mapping[str, object]], Mapping[str, PortFn]] | None = None
    box_for: Callable[[Point, Orientation, Mapping[str, object]], Box] | None = None

    def bounds(self, at: Point, orientation: Orientation, params: Mapping[str, object]) -> Box:
        """The bounding box of an element with ``params`` (``box_for`` when its size
        depends on them)."""
        return (
            self.box(at, orientation)
            if self.box_for is None
            else self.box_for(at, orientation, params)
        )

    def named_ports(self, params: Mapping[str, object]) -> Mapping[str, PortFn]:
        """The type's named ports for an element with ``params``."""
        return self.ports if self.ports_for is None else self.ports_for(params)


def _draw_battery(inp: SymbolInput, theme: Theme) -> str:
    level = inp.values["level"].number
    fill = None if level is None else level / 100
    return battery(inp.at[0], inp.at[1], fill, inp.status, theme)


DEFAULT_CLOSED_STATES = frozenset({"on", "closed"})
DEFAULT_CONNECTED_STATES = frozenset({"on", "connected", "grid", "closed"})

type ParamsValidator = Callable[[Mapping[str, object]], Mapping[str, object]]


def _state_lists(**defaults: frozenset[str]) -> ParamsValidator:
    """Params whose entries are optional lists of state strings (lowercased)."""

    def validate(raw: Mapping[str, object]) -> Mapping[str, object]:
        _check_known(raw, defaults)
        out = {}
        for name, default in defaults.items():
            states = raw.get(name, default)
            if isinstance(states, str) or not isinstance(states, (list, tuple, frozenset, set)):
                raise ValueError(f"{name!r} must be a list of state strings")
            out[name] = frozenset(str(s).strip().lower() for s in states)
        return out

    return validate


def _state_list_params(name: str, default: frozenset[str]) -> ParamsValidator:
    """Params with one optional entry: ``name``, a list of state strings (lowercased)."""
    return _state_lists(**{name: default})


def _mirrorable(validate: ParamsValidator) -> ParamsValidator:
    """``validate`` plus ``mirror``, true or false (see ``mirrorable``)."""

    def wrapped(raw: Mapping[str, object]) -> Mapping[str, object]:
        mirror = raw.get("mirror", False)
        if not isinstance(mirror, bool):
            raise ValueError("'mirror' must be true or false")
        return {**validate({k: v for k, v in raw.items() if k != "mirror"}), "mirror": mirror}

    return wrapped


def _is_mirrored(params: Mapping[str, object]) -> bool:
    return params.get("mirror") is True


def _reflect(point: Point, at: Point, vertical: bool) -> Point:
    """``point`` reflected through ``at``: top to bottom when ``vertical``, else left to
    right (written ``0.0 - v`` so a zero stays 0.0, not -0.0)."""
    x, y = point
    return (x, 2 * at[1] + (0.0 - y)) if vertical else (2 * at[0] + (0.0 - x), y)


def mirrorable(spec: SymbolSpec, *, glyph: bool, along: bool = False) -> SymbolSpec:
    """``spec`` taking ``mirror: true``, which reverses the symbol: left to right, or,
    for a two-terminal symbol (``along``), along its conductor (bottom to top when
    vertical). Ports and box follow; the glyph too when ``glyph`` (a glyph that is
    symmetric, or carries text, keeps its own)."""

    def vertical(orientation: Orientation) -> bool:
        return along and orientation is Orientation.VERTICAL

    def flipped(port: PortFn) -> PortFn:
        def flip(at: Point, orientation: Orientation) -> Port:
            p = port(at, orientation)
            v = vertical(orientation)
            direction = None if p.direction is None else _reflect(p.direction, (0.0, 0.0), v)
            return Port(_reflect(p.point, at, v), direction)

        return flip

    def ports_for(params: Mapping[str, object]) -> Mapping[str, PortFn]:
        named = spec.named_ports(params)
        return {n: flipped(p) for n, p in named.items()} if _is_mirrored(params) else named

    def box_for(at: Point, orientation: Orientation, params: Mapping[str, object]) -> Box:
        box = spec.bounds(at, orientation, params)
        if not _is_mirrored(params):
            return box
        (x1, y1), (x2, y2) = (
            _reflect(corner, at, vertical(orientation))
            for corner in ((box.left, box.top), (box.right, box.bottom))
        )
        return Box(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    def draw(inp: SymbolInput, theme: Theme) -> str:
        drawn = spec.draw(inp, theme)
        if not _is_mirrored(inp.params):
            return drawn
        x, y = inp.at
        matrix = (
            f"1 0 0 -1 0 {svg.fmt(2 * y)}"
            if vertical(inp.orientation)
            else f"-1 0 0 1 {svg.fmt(2 * x)} 0"
        )
        return svg.element("g", {"transform": f"matrix({matrix})"}, [drawn])

    return replace(
        spec,
        params=_mirrorable(spec.params),
        ports_for=ports_for,
        box_for=box_for,
        draw=draw if glyph else spec.draw,
    )


def _in_states(
    inp: SymbolInput, param: str, default: frozenset[str], channel: str = "state"
) -> bool | None:
    """Whether ``channel`` is one of the ``param`` states; ``None`` without data."""
    raw = inp.values[channel].raw
    states = inp.params.get(param, default)
    assert isinstance(states, frozenset)
    return None if raw is None else str(raw).strip().lower() in states


def _terminal(box: Callable[[Point, Orientation], Box], side: float) -> PortFn:
    """A port at the start (side -1: left, or top when vertical) or end (+1) of ``box``."""

    def port(at: Point, orientation: Orientation) -> Port:
        b = box(at, orientation)
        if orientation is Orientation.VERTICAL:
            return Port((at[0], b.top if side < 0 else b.bottom), (0.0, side))
        return Port((b.left if side < 0 else b.right, at[1]), (side, 0.0))

    return port


def _panel_ports() -> dict[str, PortFn]:
    """A load panel's per-breaker ports (``l1``-``l4``, ``r1``-``r4``)."""

    return _named_ports(lambda at: panel_breaker_ports(*at))


def _draw_breaker(inp: SymbolInput, theme: Theme) -> str:
    closed = _in_states(inp, "closed", DEFAULT_CLOSED_STATES)
    return breaker(*inp.at, closed, inp.status, inp.orientation, theme)


def _draw_smart_breaker(inp: SymbolInput, theme: Theme) -> str:
    closed = _in_states(inp, "closed", DEFAULT_CLOSED_STATES)
    return breaker(*inp.at, closed, inp.status, inp.orientation, theme, actuator=True)


def _draw_ats(inp: SymbolInput, theme: Theme) -> str:
    connected = _in_states(inp, "connected", DEFAULT_CONNECTED_STATES)
    return transfer_switch(*inp.at, connected, inp.status, inp.orientation, theme)


#: Longest meter label that fits inside the circle.
MAX_METER_LABEL = 5


def _label_params(default: str) -> ParamsValidator:
    """Params with one optional entry: ``label``, a short text drawn inside the symbol."""

    def validate(raw: Mapping[str, object]) -> Mapping[str, object]:
        _check_known(raw, {"label"})
        label = raw.get("label", default)
        if not isinstance(label, str) or not 0 < len(label) <= MAX_METER_LABEL:
            raise ValueError(f"'label' must be text of 1 to {MAX_METER_LABEL} characters")
        return {"label": label}

    return validate


def _draw_meter(inp: SymbolInput, theme: Theme) -> str:
    label = inp.params["label"]
    assert isinstance(label, str)
    return meter(*inp.at, label, inp.status, theme)


def _meter_box(at: Point, _orientation: Orientation) -> Box:
    return meter_box(*at)


_METER_PORTS = {"in": _terminal(_meter_box, -1.0), "out": _terminal(_meter_box, 1.0)}


def _combiner_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, {"inputs"})
    inputs = raw.get("inputs", 2)
    if not _number(inputs, 1, MAX_INPUTS, whole=True):
        raise ValueError(f"'inputs' must be a whole number from 1 to {MAX_INPUTS}")
    return {"inputs": inputs}


def _inputs(params: Mapping[str, object]) -> int:
    inputs = params.get("inputs", 2)
    assert isinstance(inputs, int)
    return inputs


def _combiner_ports(params: Mapping[str, object]) -> Mapping[str, PortFn]:
    inputs = _inputs(params)

    def port_in(index: int) -> PortFn:
        return lambda at, orientation: input_port(*at, orientation, inputs, index)

    ports = {f"in{i + 1}": port_in(i) for i in range(inputs)}
    return {**ports, "out": lambda at, orientation: output_port(*at, orientation)}


def _draw_combiner(inp: SymbolInput, theme: Theme) -> str:
    return combiner(*inp.at, _inputs(inp.params), inp.status, inp.orientation, theme)


DEFAULT_OPEN_STATES = frozenset({"open", "on"})
DEFAULT_MOVING_STATES = frozenset({"opening", "closing"})


def _valve_state(inp: SymbolInput) -> ValveState:
    raw = inp.values["state"].raw
    if raw is None:
        return ValveState.UNKNOWN
    state = str(raw).strip().lower()
    for param, result in (("open", ValveState.OPEN), ("moving", ValveState.MOVING)):
        states = inp.params[param]
        assert isinstance(states, frozenset)
        if state in states:
            return result
    return ValveState.CLOSED


def _draw_valve(body: Body) -> Callable[[SymbolInput, Theme], str]:
    def draw(inp: SymbolInput, theme: Theme) -> str:
        state = _valve_state(inp)
        actuated = inp.params["actuated"] is True
        return valve(*inp.at, body, state, inp.status, inp.orientation, theme, actuated)

    return draw


def _valve_box(at: Point, orientation: Orientation) -> Box:
    return valve_box(*at, orientation)


def _valve_bounds(at: Point, orientation: Orientation, params: Mapping[str, object]) -> Box:
    return valve_box(*at, orientation, params.get("actuated") is True)


def _valve_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    actuated = raw.get("actuated", False)
    if not isinstance(actuated, bool):
        raise ValueError("'actuated' must be true or false")
    states = _state_lists(open=DEFAULT_OPEN_STATES, moving=DEFAULT_MOVING_STATES)(
        {k: v for k, v in raw.items() if k != "actuated"}
    )
    return {**states, "actuated": actuated}


def _valve_spec(type_name: str, body: Body) -> SymbolSpec:
    return SymbolSpec(
        type=type_name,
        channels=("state", "position"),
        required=frozenset({"state"}),
        primary="state",
        numeric=frozenset({"position"}),
        box=_valve_box,
        draw=_draw_valve(body),
        params=_valve_params,
        ports={"in": _terminal(_valve_box, -1.0), "out": _terminal(_valve_box, 1.0)},
        box_for=_valve_bounds,
    )


DEFAULT_HEATING_STATES = frozenset({"on", "heating"})


def _draw_water_heater(inp: SymbolInput, theme: Theme) -> str:
    heating = _in_states(inp, "heating", DEFAULT_HEATING_STATES, channel="heating")
    return water_heater(*inp.at, heating, inp.status, theme)


def _outlet_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    if "facing" in raw:
        raise ValueError("'facing' is now 'mirror': true (fed from the right)")
    _check_known(raw, {"label", "outdoor", "inlets"})
    label = _label_params("OUT")({"label": raw["label"]} if "label" in raw else {})["label"]
    outdoor = raw.get("outdoor", False)
    if not isinstance(outdoor, bool):
        raise ValueError("'outdoor' must be true or false")
    inlets = raw.get("inlets", 1)
    if isinstance(inlets, bool) or inlets not in (1, 2):
        raise ValueError("'inlets' must be 1 or 2 (hot and cold)")
    return {"label": label, "outdoor": outdoor, "inlets": inlets}


def _outlet_ports(params: Mapping[str, object]) -> Mapping[str, PortFn]:
    inlets = params.get("inlets", 1)
    assert isinstance(inlets, int)
    left = _is_mirrored(params)
    return _named_ports(lambda at: inlet_ports(*at, inlets, left))


def _draw_outlet(inp: SymbolInput, theme: Theme) -> str:
    label, outdoor = inp.params["label"], inp.params["outdoor"]
    assert isinstance(label, str) and isinstance(outdoor, bool)
    return outlet(*inp.at, label, outdoor, inp.status, theme, _is_mirrored(inp.params))


#: Longest sensor code that fits inside the diamond.
MAX_SENSOR_CODE = 3
DEFAULT_ACTIVE_STATES = frozenset({"on"})


def _code_params(states: str, default: frozenset[str], **extra: object) -> ParamsValidator:
    """Params with a ``code`` (up to ``MAX_SENSOR_CODE`` characters) and a list of
    ``states``; ``extra`` names further params and their defaults, passed through."""
    lists = _state_list_params(states, default)

    def validate(raw: Mapping[str, object]) -> Mapping[str, object]:
        _check_known(raw, {"code", states, *extra})
        code = raw.get("code", "")
        if not isinstance(code, str) or len(code) > MAX_SENSOR_CODE:
            raise ValueError(f"'code' must be text of up to {MAX_SENSOR_CODE} characters")
        rest = {name: raw.get(name, value) for name, value in extra.items()}
        return {"code": code, **lists({states: raw[states]} if states in raw else {}), **rest}

    return validate


_sensor_params = _code_params("active", DEFAULT_ACTIVE_STATES)


def _draw_sensor(inp: SymbolInput, theme: Theme) -> str:
    code = inp.params["code"]
    assert isinstance(code, str)
    tripped = _in_states(inp, "active", DEFAULT_ACTIVE_STATES) is True
    return sensor(*inp.at, code, tripped, inp.status, theme)


def _gauge_params(raw: Mapping[str, object], default: str = "auto") -> Mapping[str, object]:
    if "unit" in raw:
        raise ValueError("'unit' goes on the binding: bind: {value: {entity: ..., unit: kPa}}")
    _check_known(raw, {"format"})
    fmt = raw.get("format", default)
    if not isinstance(fmt, str) or not is_valid_format(fmt):
        raise ValueError(f"unknown format {fmt!r}; use a named format or a format string")
    return {"format": fmt}


def _draw_gauge(inp: SymbolInput, theme: Theme) -> str:
    fmt = inp.params["format"]
    assert isinstance(fmt, str)
    return gauge(*inp.at, format_value(inp.values["value"], fmt), inp.status, theme)


#: A radon reading's default format: Home Assistant reports Bq/m³; bind it with
#: ``scale: 0.027027`` (1 pCi/L = 37 Bq/m³) to read pCi/L.
RADON_FORMAT = "{:.1f} pCi/L"


def _radon_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    return _gauge_params(raw, RADON_FORMAT)


def _draw_radon(inp: SymbolInput, theme: Theme) -> str:
    fmt = inp.params["format"]
    assert isinstance(fmt, str)
    return radon(*inp.at, format_value(inp.values["value"], fmt), inp.status, theme)


def _fitting_spec(
    type_name: str,
    box: Callable[[float, float, Orientation], Box],
    draw: Callable[[float, float, Status, Orientation, Theme], str],
    channels: tuple[str, ...] = ("state",),
) -> SymbolSpec:
    """An unpowered inline fitting: optional bindings, in on the left, out on the right."""

    def spec_box(at: Point, orientation: Orientation) -> Box:
        return box(*at, orientation)

    def ends(side: float) -> PortFn:
        def port(at: Point, orientation: Orientation) -> Port:
            # The pipe axis runs through the center, even where the box reaches
            # past the body (the PRV's dome).
            b = spec_box(at, orientation)
            if orientation is Orientation.VERTICAL:
                return Port((at[0], b.top if side < 0 else b.bottom), (0.0, side))
            return Port((b.left if side < 0 else b.right, at[1]), (side, 0.0))

        return port

    return SymbolSpec(
        type=type_name,
        channels=channels,
        primary=channels[0],
        numeric=frozenset(c for c in channels if c != "state"),
        box=spec_box,
        draw=lambda inp, theme: draw(*inp.at, inp.status, inp.orientation, theme),
        ports={"in": ends(-1.0), "out": ends(1.0)},
    )


MAX_TANK_TAG = 4


def _tank_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, {"tag", "connections"})
    tag = raw.get("tag", "")
    if not isinstance(tag, str) or len(tag) > MAX_TANK_TAG:
        raise ValueError(f"'tag' must be text of up to {MAX_TANK_TAG} characters")
    connections = raw.get("connections", Connections.TOP.value)
    if connections not in {c.value for c in Connections}:
        raise ValueError(f"'connections' must be one of: {', '.join(c.value for c in Connections)}")
    return {"tag": tag, "connections": Connections(str(connections))}


def _tank_ports(params: Mapping[str, object]) -> Mapping[str, PortFn]:
    connections = params.get("connections", Connections.TOP)
    assert isinstance(connections, Connections)
    return _named_ports(lambda at: tank_ports(*at, connections))


def _draw_tank(inp: SymbolInput, theme: Theme) -> str:
    tag = inp.params["tag"]
    assert isinstance(tag, str)
    return tank(*inp.at, tag, inp.status, theme)


DEFAULT_RUNNING_STATES = frozenset({"on", "running"})


def _draw_pump(inp: SymbolInput, theme: Theme) -> str:
    running = _in_states(inp, "running", DEFAULT_RUNNING_STATES) is True
    return pump(*inp.at, running, inp.status, inp.orientation, theme)


def _pump_box(at: Point, _orientation: Orientation) -> Box:
    return pump_box(*at)


DEFAULT_GENERATING_STATES = frozenset({"on", "running", "exercising"})
#: Charger states with a car plugged in: common integration states and OCPP's.
DEFAULT_PLUGGED_STATES = frozenset(
    {
        "on",
        "connected",
        "plugged",
        "plugged_in",
        "preparing",
        "suspended_ev",
        "suspendedev",
        "suspended_evse",
        "suspendedevse",
        "finishing",
        "charging",
    }
)
DEFAULT_CHARGING_STATES = frozenset({"charging"})
DEFAULT_HUMIDIFYING_ACTIONS = frozenset({"humidifying", "on"})


def _draw_ev_charger(inp: SymbolInput, theme: Theme) -> str:
    charging = _in_states(inp, "charging", DEFAULT_CHARGING_STATES) is True
    plugged = charging or _in_states(inp, "plugged", DEFAULT_PLUGGED_STATES) is True
    return ev_charger(*inp.at, plugged, charging, inp.status, theme)


def _validate_appliance(raw: Mapping[str, object]) -> Mapping[str, object]:
    params = _code_params("running", DEFAULT_RUNNING_STATES, threshold=None)(raw)
    threshold = params["threshold"]
    if threshold is not None and not _number(threshold, -math.inf, math.inf):
        raise ValueError("'threshold' must be a number")
    if threshold is not None and "running" in raw:
        raise ValueError("use 'running' (states) or 'threshold' (a reading), not both")
    return params


def _draw_appliance(inp: SymbolInput, theme: Theme) -> str:
    code, threshold = inp.params["code"], inp.params["threshold"]
    assert isinstance(code, str)
    if isinstance(threshold, (int, float)):
        reading = inp.values["state"].number
        running = reading is not None and reading > threshold
    else:
        running = _in_states(inp, "running", DEFAULT_RUNNING_STATES) is True
    return appliance(*inp.at, code, running, inp.status, theme)


SWINGS = {"up": -1.0, "left": -1.0, "down": 1.0, "right": 1.0}
DEFAULT_OPEN_CONTACT = frozenset({"on", "open"})


def _opening_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, {"kind", "length", "swing", "hinge", "open", "angle"})
    kind = raw.get("kind", OpeningKind.DOOR.value)
    if kind not in {k.value for k in OpeningKind}:
        raise ValueError("'kind' must be door, window or overhead")
    angle = raw.get("angle")
    if angle is not None and not _number(angle, -180, 180):
        raise ValueError("'angle' must be a number of degrees from -180 to 180")
    length = raw.get("length", 36)
    if not _number(length, 8, 400):
        raise ValueError("'length' must be a number from 8 to 400")
    swing = raw.get("swing", "up")
    if swing not in SWINGS:
        raise ValueError(f"'swing' must be one of: {', '.join(SWINGS)}")
    hinge = raw.get("hinge", "start")
    if hinge not in ("start", "end"):
        raise ValueError("'hinge' must be start or end")
    states = _state_list_params("open", DEFAULT_OPEN_CONTACT)(
        {"open": raw["open"]} if "open" in raw else {}
    )
    return {
        "kind": OpeningKind(str(kind)),
        "length": float(length),
        "swing": SWINGS[str(swing)],
        "hinge_at_start": hinge == "start",
        "angle": None if angle is None else float(angle),
        **states,
    }


_OPENING_DEFAULTS = _opening_params({})


def _opening_bounds(at: Point, orientation: Orientation, params: Mapping[str, object]) -> Box:
    kind, length, swing, angle = params["kind"], params["length"], params["swing"], params["angle"]
    assert isinstance(kind, OpeningKind) and isinstance(length, float) and isinstance(swing, float)
    assert angle is None or isinstance(angle, float)
    return opening_box(*at, orientation is Orientation.VERTICAL, kind, length, swing, angle)


def _draw_opening(inp: SymbolInput, theme: Theme) -> str:
    p = inp.params
    kind, length, swing, hinge = p["kind"], p["length"], p["swing"], p["hinge_at_start"]
    assert isinstance(kind, OpeningKind) and isinstance(length, float)
    assert isinstance(swing, float) and isinstance(hinge, bool)
    angle = p["angle"]
    assert angle is None or isinstance(angle, float)
    is_open = _in_states(inp, "open", DEFAULT_OPEN_CONTACT) is True
    vertical = inp.orientation is Orientation.VERTICAL
    return opening(*inp.at, vertical, kind, length, swing, hinge, is_open, inp.status, theme, angle)


def _stairs_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, {"length", "width", "treads", "up"})
    length, width = raw.get("length", 100), raw.get("width", 30)
    for name, value in (("length", length), ("width", width)):
        if not _number(value, 8, 400):
            raise ValueError(f"'{name}' must be a number from 8 to 400")
    assert isinstance(length, int | float) and isinstance(width, int | float)
    treads = raw.get("treads", max(2, round(length / TREAD)))
    if not _number(treads, 2, 40, whole=True):
        raise ValueError("'treads' must be a whole number from 2 to 40")
    up = raw.get("up", "end")
    if up not in ("start", "end"):
        raise ValueError("'up' must be start (top or left) or end")
    return {"length": float(length), "width": float(width), "treads": treads, "up": up}


def _stairs_bounds(at: Point, orientation: Orientation, params: Mapping[str, object]) -> Box:
    length, width = params["length"], params["width"]
    assert isinstance(length, float) and isinstance(width, float)
    return stairs_box(*at, orientation is Orientation.VERTICAL, length, width)


def _draw_stairs(inp: SymbolInput, theme: Theme) -> str:
    p = inp.params
    length, width, treads = p["length"], p["width"], p["treads"]
    assert isinstance(length, float) and isinstance(width, float) and isinstance(treads, int)
    vertical = inp.orientation is Orientation.VERTICAL
    return stairs(*inp.at, vertical, length, width, treads, p["up"] == "start", theme)


def _draw_alarm_panel(inp: SymbolInput, theme: Theme) -> str:
    raw = inp.values["state"].raw
    state = None if raw is None else str(raw).strip().lower()
    return alarm_panel(*inp.at, state, inp.status, theme)


DEFAULT_HEATING_ACTIONS = frozenset({"heating", "on"})
DEFAULT_COOLING_ACTIONS = frozenset({"cooling"})
DEFAULT_BLOWING_ACTIONS = frozenset({"heating", "cooling", "fan", "on"})
DEFAULT_BLOWER_ON = frozenset({"on", "true", "running"})


def _cabinet_params(burner: bool, coil: bool) -> ParamsValidator:
    """Params for an air handler (``burner`` False) or furnace: the action states for
    heating, cooling and the blower, the ``blower`` channel's running states, and
    whether it has an AC ``coil``."""
    states = _state_lists(
        heating=DEFAULT_HEATING_ACTIONS,
        cooling=DEFAULT_COOLING_ACTIONS,
        blowing=DEFAULT_BLOWING_ACTIONS,
        blower_on=DEFAULT_BLOWER_ON,
    )

    def validate(raw: Mapping[str, object]) -> Mapping[str, object]:
        has_coil = raw.get("coil", coil)
        if not isinstance(has_coil, bool):
            raise ValueError("'coil' must be true or false")
        return {
            **states({k: v for k, v in raw.items() if k != "coil"}),
            "cabinet": Cabinet(coil=has_coil, burner=burner),
        }

    return validate


def _cabinet(params: Mapping[str, object]) -> Cabinet:
    cabinet = params["cabinet"]
    assert isinstance(cabinet, Cabinet)
    return cabinet


def _draw_cabinet(inp: SymbolInput, theme: Theme) -> str:
    def acting(param: str, default: frozenset[str]) -> bool:
        return _in_states(inp, param, default, channel="action") is True

    return air_handler(
        *inp.at,
        _cabinet(inp.params),
        acting("heating", DEFAULT_HEATING_ACTIONS),
        acting("cooling", DEFAULT_COOLING_ACTIONS),
        _blowing(inp),
        inp.status,
        theme,
    )


def _blowing(inp: SymbolInput) -> bool:
    """Whether the blower runs: from the ``blower`` channel when bound (no data: not
    shown running), else from the action."""
    if "blower" in inp.bound:
        return _in_states(inp, "blower_on", DEFAULT_BLOWER_ON, channel="blower") is True
    return _in_states(inp, "blowing", DEFAULT_BLOWING_ACTIONS, channel="action") is True


def _cabinet_ports(params: Mapping[str, object]) -> Mapping[str, PortFn]:
    cabinet = _cabinet(params)
    return _named_ports(lambda at: cabinet.ports(*at))


def _cabinet_spec(type_name: str, burner: bool, coil: bool) -> SymbolSpec:
    validate = _cabinet_params(burner, coil)
    default = _cabinet(validate({}))
    return SymbolSpec(
        type=type_name,
        channels=("action", "blower"),
        primary="action",
        box=lambda at, _orientation: default.box(*at),
        draw=_draw_cabinet,
        params=validate,
        ports_for=_cabinet_ports,
        box_for=lambda at, _orientation, params: _cabinet(params).box(*at),
    )


DEFAULT_COMPRESSOR_ACTIONS = frozenset({"cooling", "on"})


def _draw_condenser(inp: SymbolInput, theme: Theme) -> str:
    running = _in_states(inp, "running", DEFAULT_COMPRESSOR_ACTIONS, channel="action") is True
    return condenser(*inp.at, running, inp.status, theme)


_DAMPER_STATES = {
    ValveState.OPEN: DamperState.OPEN,
    ValveState.CLOSED: DamperState.CLOSED,
}


def _draw_damper(inp: SymbolInput, theme: Theme) -> str:
    state = _DAMPER_STATES.get(_valve_state(inp), DamperState.MOVING)
    actuated = inp.params["actuated"] is True
    return damper(*inp.at, state, actuated, inp.status, inp.orientation, theme)


def _damper_box(at: Point, orientation: Orientation) -> Box:
    return damper_box(*at, orientation)


def _damper_bounds(at: Point, orientation: Orientation, params: Mapping[str, object]) -> Box:
    return damper_box(*at, orientation, params.get("actuated") is True)


def _thermostat_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, {"format"})
    fmt = raw.get("format", "{:.0f}°")
    if not isinstance(fmt, str) or not is_valid_format(fmt):
        raise ValueError(f"unknown format {fmt!r}; use a named format or a format string")
    return {"format": fmt}


def _draw_thermostat(inp: SymbolInput, theme: Theme) -> str:
    fmt = inp.params["format"]
    assert isinstance(fmt, str)
    action = inp.values["action"].raw
    return thermostat(
        *inp.at,
        format_value(inp.values["temperature"], fmt),
        format_value(inp.values["setpoint"], fmt),
        None if action is None else str(action).strip().lower(),
        inp.status,
        theme,
    )


#: Readings most network devices report, beside their ``state``.
DEVICE_CHANNELS = ("state", "cpu", "memory", "temperature")
#: A radio node's link readings (``hops``: repeaters in between, 0 = heard directly).
RADIO_CHANNELS = ("state", "rssi", "snr", "noise_floor", "hops", "battery")


#: The most LAN ports a router breaks out.
MAX_LAN_PORTS = 12


def _router_params(raw: Mapping[str, object]) -> Mapping[str, object]:
    _check_known(raw, {"lan", "wan"})
    lan = raw.get("lan", [])
    if (
        not isinstance(lan, list | tuple)
        or len(lan) > MAX_LAN_PORTS
        or not all(_number(n, 1, 99, whole=True) for n in lan)
        or len(set(lan)) != len(lan)
    ):
        raise ValueError(
            f"'lan' must list up to {MAX_LAN_PORTS} different port numbers from 1 to 99"
        )
    wan = raw.get("wan")
    if wan is not None and (not _number(wan, 1, 99, whole=True) or wan in lan):
        raise ValueError("'wan' must be a port number from 1 to 99, not one of the 'lan' ports")
    return {"lan": tuple(lan), "wan": wan}


def _lan(params: Mapping[str, object]) -> tuple[int, ...]:
    lan = params.get("lan", ())
    assert isinstance(lan, tuple)
    return lan


def _wan(params: Mapping[str, object]) -> int | None:
    wan = params.get("wan")
    assert wan is None or isinstance(wan, int)
    return wan


def _router_ports(params: Mapping[str, object]) -> Mapping[str, PortFn]:
    lan, wan = _lan(params), _wan(params)
    mirror = _is_mirrored(params)
    return _named_ports(lambda at: router_ports(*at, lan, wan, mirror))


def _network_spec(
    type_name: str,
    box: Callable[[float, float], Box],
    draw: Callable[[float, float, Status, Theme], str],
    channels: tuple[str, ...] = DEVICE_CHANNELS,
) -> SymbolSpec:
    """A network device: ``state`` (primary, for status maps) plus numeric readings."""
    return SymbolSpec(
        type=type_name,
        channels=channels,
        primary="state",
        numeric=frozenset(channels[1:]),
        box=lambda at, _orientation: box(*at),
        draw=lambda inp, theme: draw(*inp.at, inp.status, theme),
    )


def _breaker_box(at: Point, _orientation: Orientation) -> Box:
    return breaker_box(*at)


def _ats_box(at: Point, orientation: Orientation) -> Box:
    return ats_box(*at, orientation)


_SPECS: Mapping[str, SymbolSpec] = {
    "electric_meter": SymbolSpec(
        type="electric_meter",
        channels=("power", "energy"),
        primary="power",
        numeric=frozenset({"power", "energy"}),
        box=_meter_box,
        draw=_draw_meter,
        params=_label_params("kWh"),
        ports=_METER_PORTS,
    ),
    "water_meter": SymbolSpec(
        type="water_meter",
        channels=("flow", "total"),
        primary="flow",
        numeric=frozenset({"flow", "total"}),
        box=_meter_box,
        draw=_draw_meter,
        params=_label_params("GAL"),
        ports=_METER_PORTS,
    ),
    "combiner": SymbolSpec(
        type="combiner",
        channels=("power",),
        primary="power",
        numeric=frozenset({"power"}),
        box=lambda at, orientation: combiner_box(*at, orientation),
        draw=_draw_combiner,
        params=_combiner_params,
        ports_for=_combiner_ports,
    ),
    "smart_breaker": SymbolSpec(
        type="smart_breaker",
        channels=("state", "power"),
        required=frozenset({"state"}),
        primary="state",
        numeric=frozenset({"power"}),
        box=_breaker_box,
        draw=_draw_smart_breaker,
        params=_state_list_params("closed", DEFAULT_CLOSED_STATES),
        ports={"in": _terminal(_breaker_box, -1.0), "out": _terminal(_breaker_box, 1.0)},
    ),
    "ball_valve": _valve_spec("ball_valve", Body.BALL),
    "globe_valve": _valve_spec("globe_valve", Body.GLOBE),
    "check_valve": _fitting_spec("check_valve", check_box, check_valve),
    "backflow_preventer": _fitting_spec("backflow_preventer", bfp_box, backflow_preventer),
    "prv": _fitting_spec("prv", prv_box, prv, channels=("pressure",)),
    "gas_meter": SymbolSpec(
        type="gas_meter",
        channels=("flow", "total"),
        primary="flow",
        numeric=frozenset({"flow", "total"}),
        box=_meter_box,
        draw=_draw_meter,
        params=_label_params("CCF"),
        ports=_METER_PORTS,
    ),
    "tank": SymbolSpec(
        type="tank",
        channels=("state",),
        primary="state",
        box=lambda at, _orientation: tank_box(*at),
        draw=_draw_tank,
        params=_tank_params,
        ports_for=_tank_ports,
    ),
    "pump": SymbolSpec(
        type="pump",
        channels=("state", "power"),
        primary="state",
        numeric=frozenset({"power"}),
        box=_pump_box,
        draw=_draw_pump,
        params=_state_list_params("running", DEFAULT_RUNNING_STATES),
        ports={"in": _terminal(_pump_box, -1.0), "out": _terminal(_pump_box, 1.0)},
    ),
    "water_heater": SymbolSpec(
        type="water_heater",
        channels=("temperature", "heating"),
        primary="temperature",
        numeric=frozenset({"temperature"}),
        box=lambda at, _orientation: heater_box(*at),
        draw=_draw_water_heater,
        params=_state_list_params("heating", DEFAULT_HEATING_STATES),
        ports={
            "cold": lambda at, _orientation: cold_port(at),
            "hot": lambda at, _orientation: hot_port(at),
            "gas": lambda at, _orientation: gas_port(at),
        },
    ),
    "generator": SymbolSpec(
        type="generator",
        channels=("state", "power", "fuel"),
        primary="state",
        numeric=frozenset({"power", "fuel"}),
        box=lambda at, _orientation: generator_box(*at),
        draw=lambda inp, theme: generator(
            *inp.at,
            _in_states(inp, "running", DEFAULT_GENERATING_STATES) is True,
            inp.status,
            theme,
        ),
        params=_state_list_params("running", DEFAULT_GENERATING_STATES),
        ports={"out": _terminal(lambda at, _orientation: generator_box(*at), 1.0)},
    ),
    "ev_charger": SymbolSpec(
        type="ev_charger",
        channels=("state", "power"),
        primary="state",
        numeric=frozenset({"power"}),
        box=lambda at, _orientation: charger_box(*at),
        draw=_draw_ev_charger,
        params=_state_lists(plugged=DEFAULT_PLUGGED_STATES, charging=DEFAULT_CHARGING_STATES),
        ports=_named_ports(lambda at: charger_ports(*at)),
    ),
    "humidifier": SymbolSpec(
        type="humidifier",
        channels=("action", "humidity", "setpoint", "panel"),
        primary="action",
        numeric=frozenset({"humidity", "setpoint", "panel"}),
        box=lambda at, _orientation: humidifier_box(*at),
        draw=lambda inp, theme: humidifier(
            *inp.at,
            _in_states(inp, "humidifying", DEFAULT_HUMIDIFYING_ACTIONS, "action") is True,
            inp.status,
            theme,
        ),
        params=_state_list_params("humidifying", DEFAULT_HUMIDIFYING_ACTIONS),
        ports=_named_ports(lambda at: humidifier_ports(*at)),
    ),
    "appliance": SymbolSpec(
        type="appliance",
        channels=("state", "power"),
        primary="state",
        numeric=frozenset({"power"}),
        box=lambda at, _orientation: appliance_box(*at),
        draw=_draw_appliance,
        params=_validate_appliance,
    ),
    "outlet": SymbolSpec(
        type="outlet",
        channels=("state",),
        primary="state",
        box=lambda at, _orientation: outlet_box(*at),
        draw=_draw_outlet,
        params=_mirrorable(_outlet_params),
        ports_for=_outlet_ports,
    ),
    "sensor": SymbolSpec(
        type="sensor",
        channels=("state",),
        primary="state",
        box=lambda at, _orientation: sensor_box(*at),
        draw=_draw_sensor,
        params=_sensor_params,
    ),
    "gauge": SymbolSpec(
        type="gauge",
        channels=("value",),
        required=frozenset({"value"}),
        primary="value",
        numeric=frozenset({"value"}),
        box=lambda at, _orientation: gauge_box(*at),
        draw=_draw_gauge,
        params=_gauge_params,
    ),
    "radon": SymbolSpec(
        type="radon",
        channels=("value",),
        required=frozenset({"value"}),
        primary="value",
        numeric=frozenset({"value"}),
        box=lambda at, _orientation: radon_box(*at),
        draw=_draw_radon,
        params=_radon_params,
    ),
    "opening": SymbolSpec(
        type="opening",
        channels=("state",),
        primary="state",
        box=lambda at, orientation: _opening_bounds(at, orientation, _OPENING_DEFAULTS),
        draw=_draw_opening,
        params=_opening_params,
        box_for=_opening_bounds,
    ),
    "stairs": SymbolSpec(
        type="stairs",
        channels=(),
        primary="",
        box=lambda at, orientation: _stairs_bounds(at, orientation, _stairs_params({})),
        draw=_draw_stairs,
        params=_stairs_params,
        box_for=_stairs_bounds,
    ),
    "alarm_panel": SymbolSpec(
        type="alarm_panel",
        channels=("state",),
        required=frozenset({"state"}),
        primary="state",
        box=lambda at, _orientation: alarm_panel_box(*at),
        draw=_draw_alarm_panel,
    ),
    "furnace": _cabinet_spec("furnace", burner=True, coil=False),
    "air_handler": _cabinet_spec("air_handler", burner=False, coil=True),
    "condenser": SymbolSpec(
        type="condenser",
        channels=("action", "power"),
        primary="action",
        numeric=frozenset({"power"}),
        box=lambda at, _orientation: condenser_box(*at),
        draw=_draw_condenser,
        params=_state_list_params("running", DEFAULT_COMPRESSOR_ACTIONS),
        ports={"refrigerant": lambda at, _orientation: condenser_port(*at)},
    ),
    "damper": SymbolSpec(
        type="damper",
        channels=("state", "position"),
        required=frozenset({"state"}),
        primary="state",
        numeric=frozenset({"position"}),
        box=_damper_box,
        draw=_draw_damper,
        params=_valve_params,
        ports={"in": _terminal(_damper_box, -1.0), "out": _terminal(_damper_box, 1.0)},
        box_for=_damper_bounds,
    ),
    "thermostat": SymbolSpec(
        type="thermostat",
        channels=("temperature", "setpoint", "action"),
        required=frozenset({"temperature"}),
        primary="temperature",
        numeric=frozenset({"temperature", "setpoint"}),
        box=lambda at, _orientation: thermostat_box(*at),
        draw=_draw_thermostat,
        params=_thermostat_params,
    ),
    "router": replace(
        _network_spec("router", router_box, router),
        params=_mirrorable(_router_params),
        box_for=lambda at, _orientation, params: router_box(
            *at, len(_lan(params)), _wan(params) is not None
        ),
        ports_for=_router_ports,
        draw=lambda inp, theme: router(
            *inp.at, inp.status, theme, _lan(inp.params), _wan(inp.params), _is_mirrored(inp.params)
        ),
    ),
    "network_switch": _network_spec("network_switch", switch_box, network_switch),
    "access_point": _network_spec(
        "access_point", ap_box, access_point, channels=(*DEVICE_CHANNELS, "clients")
    ),
    "host": _network_spec("host", host_box, host),
    "radio": _network_spec("radio", radio_box, radio, channels=RADIO_CHANNELS),
    "transfer_switch": SymbolSpec(
        type="transfer_switch",
        channels=("state",),
        required=frozenset({"state"}),
        primary="state",
        box=_ats_box,
        draw=_draw_ats,
        params=_state_list_params("connected", DEFAULT_CONNECTED_STATES),
        ports={"grid": _terminal(_ats_box, -1.0), "load": _terminal(_ats_box, 1.0)},
    ),
    "load_panel": SymbolSpec(
        type="load_panel",
        channels=("power",),
        primary="power",
        numeric=frozenset({"power"}),
        box=lambda at, _orientation: load_panel_box(*at),
        draw=lambda inp, theme: load_panel(*inp.at, inp.status, theme),
        ports=_panel_ports(),
    ),
    "solar_panel": SymbolSpec(
        type="solar_panel",
        channels=("power",),
        required=frozenset({"power"}),
        primary="power",
        numeric=frozenset({"power"}),
        box=lambda at, _orientation: panel_box(*at),
        draw=lambda inp, theme: solar_panel(*inp.at, inp.status, theme),
    ),
    "battery": SymbolSpec(
        type="battery",
        channels=("level", "power"),
        required=frozenset({"level"}),
        primary="level",
        numeric=frozenset({"level", "power"}),
        box=lambda at, _orientation: battery_box(*at),
        draw=_draw_battery,
    ),
    "breaker": SymbolSpec(
        type="breaker",
        channels=("state",),
        required=frozenset({"state"}),
        primary="state",
        box=_breaker_box,
        draw=_draw_breaker,
        params=_state_list_params("closed", DEFAULT_CLOSED_STATES),
        ports={"in": _terminal(_breaker_box, -1.0), "out": _terminal(_breaker_box, 1.0)},
    ),
}


#: The types that take ``mirror`` (see ``mirrorable``), by (whether the glyph flips,
#: whether they reverse along a conductor). A symmetric glyph or one carrying text
#: stays as drawn. ``router`` and ``outlet`` mirror themselves, text upright.
_MIRRORED: Mapping[tuple[bool, bool], tuple[str, ...]] = {
    (False, False): ("furnace", "air_handler", "condenser", "humidifier", "tank"),
    (True, False): ("water_heater",),
    (False, True): ("electric_meter", "water_meter", "gas_meter"),
    (True, True): (
        "generator",
        "combiner",
        "transfer_switch",
        "breaker",
        "smart_breaker",
        "ball_valve",
        "globe_valve",
        "damper",
        "check_valve",
        "backflow_preventer",
        "prv",
        "pump",
    ),
}

REGISTRY: Mapping[str, SymbolSpec] = {
    **_SPECS,
    **{
        name: mirrorable(_SPECS[name], glyph=glyph, along=along)
        for (glyph, along), names in _MIRRORED.items()
        for name in names
    },
}


def get_symbol(type_name: str) -> SymbolSpec:
    """Look up a symbol type; raises ``KeyError`` for unknown types."""
    return REGISTRY[type_name]


@cache
def glyph_spec(g: Glyph) -> SymbolSpec:
    """The symbol type for a user-defined glyph: ``state`` (primary) plus its numeric
    channels, its box and ports; it takes no params of its own."""

    def draw(inp: SymbolInput, theme: Theme) -> str:
        raw = inp.values["state"].raw
        state = None if raw is None else str(raw).strip().lower()
        return glyph(*inp.at, g, state, inp.status, theme)

    return SymbolSpec(
        type=g.name,
        channels=("state", *g.channels),
        primary="state",
        numeric=frozenset(g.channels),
        box=lambda at, _orientation: glyph_box(*at, g),
        draw=draw,
        ports=_named_ports(lambda at: glyph_ports(*at, g)),
    )


def symbol_spec(type_name: str, params: Mapping[str, object]) -> SymbolSpec:
    """The spec for an element of ``type_name`` with ``params``: a glyph's from the
    glyph it carries (``params["glyph"]``), else the registered type's."""
    g = params.get("glyph")
    return glyph_spec(g) if isinstance(g, Glyph) else REGISTRY[type_name]
