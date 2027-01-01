"""Strip charts: the recorded values behind an alert, and the limits they are tested by.

Each value has a strip of its own (``mfdhome.mfd.strips``): a number is drawn as a
trace with its limits across it, a state as bands. A lane above them shows when
the alert was waiting out its hold, raised, acknowledged and cleared. Traces are
in the text color, because the status colors belong to the limits and the lane.

Pure: the caller supplies the recording, the events and the times.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

from mfdhome.conditions.describe import duration, predicate
from mfdhome.conditions.evaluate import EvalContext, check
from mfdhome.conditions.model import Op, RefOperand
from mfdhome.conditions.values import Value, as_number, read
from mfdhome.layout.anchors import Box
from mfdhome.layout.path import Point
from mfdhome.mfd.history import AlertEvent, EventKind
from mfdhome.mfd.strips import Strip, Test
from mfdhome.model.alert import AlertDef, Severity
from mfdhome.model.binding import EntityRef, Status
from mfdhome.model.recording import Recording
from mfdhome.model.state import EntityState
from mfdhome.render.alerts import SEVERITY_STATUS
from mfdhome.render.page import document
from mfdhome.symbols import svg
from mfdhome.symbols.format import auto_format, format_value
from mfdhome.symbols.style import CHAR_WIDTH, dotted, fit, text_at
from mfdhome.symbols.tile import TileLook, panel
from mfdhome.themes.target import Target
from mfdhome.themes.theme import Theme

_RAISES = (EventKind.RAISED, EventKind.ESCALATED)
_ORDERING = (Op.LT, Op.LE, Op.GT, Op.GE, Op.BETWEEN)

MARGIN = 16.0
#: Columns beside the plot: the scale's numbers on the left, the limits on the right.
LEFT, RIGHT = 100.0, 190.0
TITLE_HEIGHT = 40.0
LANE_HEIGHT = 26.0
NAME_HEIGHT = 24.0
AXIS_HEIGHT = 26.0
GAP = 12.0  # between strips
BAND_HEIGHT = 30.0  # a state's strip
MIN_PLOT = 60.0  # the least height a number's strip is useful at
SMALL = 0.8  # the size of scale and limit texts, relative to the theme's

#: Every limit is dashed, so that it can't be taken for a trace without color.
LIMIT_DASHES = "12 6"

#: Seconds between time labels: the first that leaves room for them is used.
_TIME_STEPS = (60, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800)
#: The same for a strip of ages, which reads in hours and days.
_AGE_STEPS = (1, 10, 30, *_TIME_STEPS, 604800, 2592000)


@dataclass(frozen=True)
class Chart:
    """What to draw: ``alert``'s ``strips`` from ``start`` to ``end``.

    ``recording`` holds the values as the alert read them; it may begin after
    ``start`` and end before ``end``. ``events`` are the alert's, oldest first,
    ``waits`` the times it was held back by its hold, and ``before`` the severity
    it already had when the recording starts. Times are labeled in ``tz``.
    """

    alert: AlertDef
    strips: tuple[Strip, ...]
    recording: Recording
    start: datetime
    end: datetime
    events: tuple[AlertEvent, ...] = ()
    waits: tuple[tuple[datetime, datetime], ...] = ()
    before: Severity | None = None
    tz: tzinfo | None = None


def chart_window(
    events: Sequence[AlertEvent], before: Severity | None, now: datetime, span: timedelta
) -> tuple[datetime, datetime]:
    """The stretch of ``span`` to show at ``now``: up to the present for an alert that
    is active or was never raised, else around when it was last raised."""
    active = before is not None
    raised: datetime | None = None
    for event in events:
        if event.kind in _RAISES:
            active = True
            raised = event.at if event.kind is EventKind.RAISED else raised
        elif event.kind is EventKind.CLEARED:
            active = False
            raised = raised or event.at  # raised before the recording
    end = now if active or raised is None else min(now, raised + span / 2)
    return end - span, end


@dataclass(frozen=True)
class _Plot:
    """A strip's drawing area and how time maps onto it."""

    box: Box
    chart: Chart
    theme: Theme

    def x(self, at: datetime) -> float:
        c = self.chart
        part = (at - c.start) / (c.end - c.start)
        return self.box.left + (self.box.right - self.box.left) * min(max(part, 0.0), 1.0)


@dataclass(frozen=True)
class _Stretch:
    """A state from ``start`` to ``end`` (``None``: nothing recorded)."""

    start: datetime
    end: datetime
    state: EntityState | None


def _stretches(ref: EntityRef, chart: Chart) -> list[_Stretch]:
    """What ``ref`` read within the chart, without the time after the recording."""
    stop = min(chart.end, chart.recording.end)
    changes = chart.recording.changes.get(ref.key, ())
    marks = [(chart.start, None), *changes]
    ends = [at for at, _ in changes] + [stop]
    out = []
    for (at, state), until in zip(marks, ends, strict=True):
        begin, until = max(at, chart.start), min(until, stop)
        if begin < until:
            out.append(_Stretch(begin, until, state))
    return out


def _value(ref: EntityRef, state: EntityState | None) -> Value:
    return Value(None) if state is None else read(ref, {ref.key: state})


type _Number = Callable[[_Stretch], tuple[float, float] | None]


def _level(ref: EntityRef, scale: float = 1.0, offset: float = 0.0) -> _Number:
    """A reading, which holds from one change to the next."""

    def number(stretch: _Stretch) -> tuple[float, float] | None:
        value = _value(ref, stretch.state).number
        return None if value is None else (value * scale + offset,) * 2

    return number


def _age(ref: EntityRef) -> _Number:
    """The age of a timestamp in seconds, which grows from one change to the next."""

    def number(stretch: _Stretch) -> tuple[float, float] | None:
        raw = _value(ref, stretch.state).raw
        try:
            when = datetime.fromisoformat(str(raw).strip())
        except ValueError:
            return None
        if when.tzinfo is None:
            return None
        return (stretch.start - when).total_seconds(), (stretch.end - when).total_seconds()

    return number


type _Run = list[tuple[datetime, float]]


def _runs(stretches: Sequence[_Stretch], number: _Number) -> list[_Run]:
    """The unbroken traces in ``stretches``: a new one starts after missing data."""
    runs: list[_Run] = []
    broken = True
    for stretch in stretches:
        values = number(stretch)
        if values is None:
            broken = True
            continue
        if broken:
            runs.append([])
            broken = False
        runs[-1] += [(stretch.start, values[0]), (stretch.end, values[1])]
    return runs


def thin(points: Sequence[Point]) -> list[Point]:
    """``points`` with at most four in each unit of x: the first, the lowest, the
    highest and the last, so that a short spike always stays."""
    out: list[Point] = []
    i = 0
    while i < len(points):
        j = i
        while j < len(points) and int(points[j][0]) == int(points[i][0]):
            j += 1
        column = range(i, j)
        keep = {i, j - 1}
        keep.add(min(column, key=lambda k: points[k][1]))
        keep.add(max(column, key=lambda k: points[k][1]))
        out += [points[k] for k in sorted(keep)]
        i = j
    return out


def _small(theme: Theme) -> float:
    return theme.font_size * SMALL


def _nice_step(span: float, count: int) -> float:
    """A step of 1, 2 or 5 times a power of ten, for about ``count`` marks in ``span``."""
    rough = span / count
    power = 10.0 ** math.floor(math.log10(rough))
    return next((m * power for m in (1, 2, 5) if m * power >= rough), 10 * power)


def _multiples(low: float, high: float, step: float) -> list[float]:
    return [i * step for i in range(math.ceil(low / step), math.floor(high / step) + 1)]


def _reading(value: float, unit: str | None, age: bool) -> str:
    """A number as the scale and the limits write it."""
    if age:
        hours, rest = divmod(round(value), 3600)
        if 0 < hours < 48 and rest >= 60:
            return f"{hours}h{rest // 60:02}m"
        return duration(timedelta(seconds=round(value)))
    match auto_format(unit):
        case "percent":
            return f"{svg.fmt(value)}%"
        case "number":
            return svg.fmt(value)
        case fmt:
            return format_value(Value(value), fmt, unit)


@dataclass(frozen=True)
class _Limit:
    """A test written beside its strip, and across it at ``runs`` (empty: no line)."""

    text: str
    severity: Severity | None
    runs: tuple[_Run, ...] = ()


def _severity(severity: Severity | None) -> str:
    return severity.value.upper() if severity else "CLEAR"


def _limits(test: Test, stretches: list[_Stretch], unit: str | None, chart: Chart) -> list[_Limit]:
    """``test`` as the limits drawn on a number's strip (two for ``between``)."""
    cond, age = test.condition, test.condition.op is Op.OLDER_THAN
    span = (stretches[0].start, chart.end) if stretches else (chart.start, chart.end)
    word = _severity(test.severity)

    def flat(value: float, symbol: str) -> _Limit:
        run = [(at, value) for at in span]
        return _Limit(f"{word} {symbol} {_reading(value, unit, age)}", test.severity, (run,))

    operand = cond.operand
    if isinstance(operand, RefOperand):
        if not isinstance(operand.ref, EntityRef):
            return []
        followed = _level(operand.ref, operand.scale, operand.offset)
        runs = _runs(_stretches(operand.ref, chart), followed)
        if not runs:
            return [_Limit(f"{word} {predicate(cond.op)} NO DATA", test.severity)]
        text = f"{word} {predicate(cond.op)} {_reading(runs[-1][-1][1], unit, age)}"
        return [_Limit(text, test.severity, tuple(runs))]
    if isinstance(operand, timedelta):
        return [flat(operand.total_seconds(), ">")]
    if cond.op is Op.UNAVAILABLE:
        return [_Limit(f"{word}: {'NO DATA' if operand else 'ANY DATA'}", test.severity)]
    values = operand if isinstance(operand, tuple) else (operand,)
    symbols = ("≥", "≤") if cond.op is Op.BETWEEN else (predicate(cond.op),) * len(values)
    return [
        flat(number, symbol)
        for value, symbol in zip(values, symbols, strict=True)
        if (number := as_number(value)) is not None
    ]


def _status(severity: Severity | None) -> Status | None:
    return SEVERITY_STATUS[severity] if severity else None


def _ink(severity: Severity | None, theme: Theme) -> str:
    status = _status(severity)
    return theme.structure_color if status is None else theme.color(status)


def _text_ink(severity: Severity | None, theme: Theme) -> str:
    status = _status(severity)
    return theme.text_color if status is None else theme.text_in(status)


def _limit_texts(limits: Sequence[tuple[float, _Limit]], box: Box, theme: Theme) -> Iterator[str]:
    """The limits' texts right of the plot, each level with its line or as near as the
    others leave room for."""
    size = _small(theme)
    step = size * 1.2
    placed = sorted(limits, key=lambda item: item[0])
    ys: list[float] = []
    for y, _ in placed:
        y = max(y, box.top + step / 2)
        ys.append(max(y, ys[-1] + step) if ys else y)
    floor = box.bottom - step / 2
    for i in reversed(range(len(ys))):
        ys[i] = min(ys[i], floor)
        floor = ys[i] - step
    for y, (_, limit) in zip(ys, placed, strict=True):
        text = fit(limit.text, RIGHT - 8, size)
        color = _text_ink(limit.severity, theme)
        yield text_at(box.right + 8, y, text, theme, size, color, anchor="start")


def _gaps(stretches: Sequence[_Stretch], ref: EntityRef, plot: _Plot) -> Iterator[str]:
    """Missing data: a dotted line halfway up, as wide as the gap."""
    theme, box = plot.theme, plot.box
    spans: list[list[float]] = []
    for stretch in stretches:
        if _value(ref, stretch.state).available:
            continue
        left, right = plot.x(stretch.start), plot.x(stretch.end)
        if spans and left - spans[-1][1] < 1:
            spans[-1][1] = right
        else:
            spans.append([left, right])
    attrs: svg.Attrs = {
        "stroke": theme.color(Status.UNAVAILABLE),
        "stroke-width": theme.line_width,
        **dotted(theme),
    }
    size = _small(theme)
    for left, right in spans:
        yield svg.line(left, box.cy, max(right, left + 1), box.cy, attrs)
        text = "NO DATA"
        if right - left > (len(text) + 2) * size * CHAR_WIDTH:
            color = theme.text_color
            yield text_at((left + right) / 2, box.cy - size, text, theme, size, color)


def _path(run: _Run, plot: _Plot, y: Callable[[float], float], attrs: svg.Attrs) -> str:
    points = thin([(plot.x(at), y(value)) for at, value in run])
    return svg.polyline(points, {"fill": "none", "stroke-linejoin": "round", **attrs})


def _scale(low: float, high: float, age: bool, height: float) -> list[float]:
    """The values marked on a number's strip from ``low`` to ``high``."""
    count = max(2, int(height // 36))
    if age:
        fits = (s for s in _AGE_STEPS if (high - low) / s <= count)
        return _multiples(low, high, next(fits, _AGE_STEPS[-1]))
    return _multiples(low, high, _nice_step(high - low, count))


def _number_strip(strip: Strip, stretches: list[_Stretch], plot: _Plot) -> list[str]:
    """A trace, its scale, and its limits across it."""
    theme, box, ref = plot.theme, plot.box, strip.ref
    age = _is_age(strip)
    unit = _unit(ref, stretches)
    runs = _runs(stretches, _age(ref) if age else _level(ref))
    limits = [lim for t in strip.tests for lim in _limits(t, stretches, unit, plot.chart)]
    values = [v for run in (*runs, *(r for lim in limits for r in lim.runs)) for _, v in run]
    parts = []
    low, high = (min(values), max(values)) if values else (0.0, 1.0)
    pad = (high - low) * 0.08 or abs(high) * 0.05 or 1.0
    low, high = (max(0.0, low - pad) if age else low - pad), high + pad

    def y(value: float) -> float:
        return box.bottom - (value - low) / (high - low) * (box.bottom - box.top)

    size = _small(theme)
    for value in _scale(low, high, age, box.bottom - box.top) if values else ():
        level = y(value)
        parts.append(svg.line(box.left, level, box.right, level, {"stroke": theme.dim}))
        text = _reading(value, unit, age)
        parts.append(
            text_at(box.left - 8, level, text, theme, size, theme.text_color, anchor="end")
        )
    for limit in limits:
        status = _status(limit.severity)
        weight = theme.weight(status) if status else 1.0
        attrs: svg.Attrs = {
            "stroke": _ink(limit.severity, theme),
            "stroke-width": 1.5 * weight,
            "stroke-dasharray": LIMIT_DASHES,
        }
        parts += [_path(run, plot, y, attrs) for run in limit.runs]
    parts += _gaps(stretches, ref, plot)
    trace: svg.Attrs = {"stroke": theme.text_color, "stroke-width": theme.symbol_stroke_width}
    parts += [_path(run, plot, y, trace) for run in runs]
    at = [(y(lim.runs[-1][-1][1]) if lim.runs else box.cy, lim) for lim in limits]
    return [*parts, *_limit_texts(at, box, theme)]


def _state_strip(strip: Strip, stretches: list[_Stretch], plot: _Plot) -> list[str]:
    """Bands that name each state, filled while one of the alert's tests on it holds."""
    theme, box, ref = plot.theme, plot.box, strip.ref
    size = _small(theme)
    tests = [t for t in strip.tests if t.severity is not None]
    bands: list[tuple[float, float, str, bool]] = []
    for stretch in stretches:
        value = _value(ref, stretch.state)
        if stretch.state is None or not value.available:
            continue
        ctx = EvalContext({ref.key: stretch.state}, now=stretch.start)
        met = any(check(t.condition, ctx) for t in tests)
        left, right, text = plot.x(stretch.start), plot.x(stretch.end), str(value.raw)
        if bands and bands[-1][2:] == (text, met) and left - bands[-1][1] < 0.01:
            bands[-1] = (bands[-1][0], right, text, met)
        elif not bands or met or right - left >= 1 or int(left) != int(bands[-1][0]):
            bands.append((left, right, text, met))
    parts = list(_gaps(stretches, ref, plot))
    for left, right, text, met in bands:
        width = max(right - left, 2.0 if met else 1.0)
        attrs: svg.Attrs = {
            "fill": theme.text_color if met else theme.background,
            "stroke": theme.text_color,
            "stroke-width": 1,
        }
        parts.append(svg.rect(left, box.top, width, box.bottom - box.top, attrs))
        label = text.upper().replace("_", " ")
        if (len(label) + 1) * size * CHAR_WIDTH <= width:
            color = theme.background if met else theme.text_color
            parts.append(text_at(left + width / 2, box.cy, label, theme, size, color))
    limits = []
    for test in strip.tests:
        cond, word = test.condition, _severity(test.severity)
        if cond.op is Op.UNAVAILABLE:
            text = "NO DATA" if cond.operand else "ANY DATA"
        else:
            options = cond.operand if isinstance(cond.operand, tuple) else (cond.operand,)
            names = ", ".join(str(o).upper().replace("_", " ") for o in options)
            text = f"{predicate(cond.op)} {names}"
        limits.append((box.cy, _Limit(f"{word} {text}", test.severity)))
    return [*parts, *_limit_texts(limits, box, theme)]


def _is_age(strip: Strip) -> bool:
    return any(t.condition.op is Op.OLDER_THAN for t in strip.tests)


def _is_number(strip: Strip, chart: Chart) -> bool:
    """Whether a strip is a trace: its tests need a number, or all its values are one."""
    if any(t.condition.op in _ORDERING for t in strip.tests) or _is_age(strip):
        return True
    values = [_value(strip.ref, s.state) for s in _stretches(strip.ref, chart)]
    known = [v for v in values if v.available]
    return bool(known) and all(v.number is not None for v in known)


def _unit(ref: EntityRef, stretches: Sequence[_Stretch]) -> str | None:
    return next((u for s in stretches if (u := _value(ref, s.state).unit)), None)


def _name(strip: Strip, chart: Chart) -> str:
    """The entity's name in Home Assistant (else its id), and the attribute's."""
    ref = strip.ref
    changes = chart.recording.changes.get(ref.key, ())
    names = (s.attributes.get("friendly_name") for _, s in changes)
    name = next((n for n in names if isinstance(n, str)), ref.entity_id)
    attribute = f" · {ref.attribute.replace('_', ' ')}" if ref.attribute else ""
    return f"{name}{attribute}".upper()


def _latest(strip: Strip, stretches: Sequence[_Stretch], number: bool) -> str:
    """The value at the right end of the strip."""
    if not stretches:
        return "---"
    last = stretches[-1]
    if _is_age(strip):
        ages = _age(strip.ref)(last)
        return f"{_reading(ages[1] // 60 * 60, None, True)} AGO" if ages else "---"
    value = _value(strip.ref, last.state)
    if number:
        return format_value(value, "auto")
    return str(value.raw).upper().replace("_", " ") if value.available else "---"


def _lane(plot: _Plot) -> list[str]:
    """The alert itself over time: waiting (HOLD), raised, acknowledged, cleared."""
    chart, theme, box = plot.chart, plot.theme, plot.box
    size = _small(theme)
    stop = min(chart.end, chart.recording.end)
    parts: list[str] = []

    def label(left: float, right: float, options: Sequence[str], color: str) -> None:
        for text in options:
            if (len(text) + 1) * size * CHAR_WIDTH <= right - left:
                parts.append(text_at(left + 5, box.cy, text, theme, size, color, anchor="start"))
                return

    for begin, end in chart.waits:
        if end <= chart.start or begin >= stop:
            continue
        left, right = plot.x(begin), plot.x(end)
        attrs: svg.Attrs = {"fill": theme.dim, "stroke": theme.structure_color, "stroke-width": 1}
        width = max(right - left, 2.0)
        parts.append(svg.rect(left, box.top, width, box.bottom - box.top, attrs))
        label(left, right, [f"HOLD {duration(chart.alert.hold)}", "HOLD"], theme.text_color)
    pieces: list[tuple[datetime, str, Severity | None, bool]] = []
    if chart.before is not None:
        pieces.append((chart.recording.start, "ACTIVE", chart.before, False))
    for event in chart.events:
        severity = event.severity or chart.alert.severity
        time = f"{event.at.astimezone(chart.tz):%H:%M}"
        match event.kind:
            case EventKind.RAISED | EventKind.ESCALATED:
                pieces.append((event.at, f"{event.kind.value.upper()} {time}", severity, False))
            case EventKind.CLEARED:
                pieces.append((event.at, f"CLEARED {time}", None, False))
            case EventKind.ACKED:
                active = bool(pieces) and pieces[-1][2] is not None
                pieces.append((event.at, f"ACK {time}", severity if active else None, True))
    if not pieces and not chart.waits:
        label(box.left - 5, box.right, ["NOT RAISED"], theme.text_color)
    ends = [*(p[0] for p in pieces[1:]), stop][: len(pieces)]
    holds = [begin for begin, _ in chart.waits]
    for (at, text, piece, acked), until in zip(pieces, ends, strict=True):
        if until <= chart.start or at >= stop:
            continue
        left, right = plot.x(at), plot.x(until)
        short = text.partition(" ")[0]
        if piece is None:  # written beside the bar, up to whatever comes next
            following = min((plot.x(b) for b in holds if b >= at), default=right)
            label(left, min(right, following), [text, short], theme.text_color)
            continue
        shape = Box(left, box.top, max(right, left + 3), box.bottom)
        drawn, color = panel(
            shape, TileLook(SEVERITY_STATUS[piece], cleared=acked), theme, opaque=True, ring=False
        )
        parts += drawn
        words = [f"{text} {_severity(piece)}", text, short]
        label(left, right, words, color)
    return parts


def _event_marks(chart: Chart, plot: _Plot) -> tuple[list[str], list[str]]:
    """What runs down behind every strip: the shading of each hold, and a line at
    each event."""
    theme, box = plot.theme, plot.box
    shades, lines = [], []

    def mark(at: datetime, color: str) -> None:
        if chart.start < at < chart.end:
            x = plot.x(at)
            lines.append(svg.line(x, box.top, x, box.bottom, {"stroke": color, "stroke-width": 1}))

    for begin, end in chart.waits:
        if end <= chart.start or begin >= chart.end:
            continue
        left, right = plot.x(begin), plot.x(end)
        shape = (left, box.top, max(right - left, 1.0), box.bottom - box.top)
        shades.append(svg.rect(*shape, {"fill": theme.dim}))
        mark(begin, theme.structure_color)
    for event in chart.events:
        raised = event.kind in _RAISES
        severity = (event.severity or chart.alert.severity) if raised else None
        mark(event.at, _ink(severity, theme))
    return shades, lines


def _time_axis(plot: _Plot) -> tuple[list[str], list[str]]:
    """(lines down through the strips, labels) at round local times."""
    chart, theme, box = plot.chart, plot.theme, plot.box
    size = _small(theme)
    room = (box.right - box.left) / (8 * size * CHAR_WIDTH)
    span = (chart.end - chart.start).total_seconds()
    step = next((s for s in _TIME_STEPS if span / s <= room), _TIME_STEPS[-1])
    offset = chart.start.astimezone(chart.tz).utcoffset() or timedelta(0)
    begin = chart.start.timestamp() + offset.total_seconds()
    lines, labels = [], []
    for local in _multiples(begin, begin + span, step):
        at = chart.start + timedelta(seconds=local - begin)
        x = plot.x(at)
        lines.append(svg.line(x, box.top, x, box.bottom, {"stroke": theme.dim}))
        shown = at.astimezone(chart.tz)
        text = f"{shown:%m-%d}" if step >= 86400 or not local % 86400 else f"{shown:%H:%M}"
        y = box.bottom + AXIS_HEIGHT / 2
        labels.append(text_at(x, y, text, theme, size, theme.text_color))
    return lines, labels


@dataclass(frozen=True)
class ChartDrawing:
    """A drawn chart without the strip along the bottom, and how many pages its strips
    take."""

    svg: str
    pages: int


def _pages(numbers: Sequence[bool], room: float) -> list[list[float]]:
    """The heights of the strips' plots, page by page: as many on each as fit in
    ``room`` (at least one)."""
    pages = []
    first = 0
    while first < len(numbers):
        for count in range(len(numbers) - first, 0, -1):
            shown = numbers[first : first + count]
            traces = shown.count(True)
            bands = (count - traces) * BAND_HEIGHT
            left = room - bands - count * NAME_HEIGHT - (count - 1) * GAP
            if left >= traces * MIN_PLOT or count == 1:
                each = max(left / traces, MIN_PLOT) if traces else 0.0
                pages.append([each if number else BAND_HEIGHT for number in shown])
                first += count
                break
    return pages


def _period(chart: Chart) -> str:
    begin, end = (t.astimezone(chart.tz) for t in (chart.start, chart.end))
    if begin.date() == end.date():
        return f"{begin:%m-%d %H:%M} - {end:%H:%M}"
    return f"{begin:%m-%d %H:%M} - {end:%m-%d %H:%M}"


def _title(text: str, note: str, width: float, theme: Theme) -> list[str]:
    big, size, color, y = (
        theme.label_font_size,
        theme.font_size,
        theme.text_color,
        TITLE_HEIGHT / 2,
    )
    fitted = fit(text, width - 3 * MARGIN - len(note) * size * CHAR_WIDTH, big)
    return [
        text_at(MARGIN, y, fitted, theme, big, color, anchor="start"),
        text_at(width - MARGIN, y, note, theme, size, color, anchor="end"),
    ]


def _drawing(parts: Sequence[str], size: tuple[float, float], theme: Theme) -> str:
    backdrop = svg.rect(0, 0, *size, {"fill": theme.background})
    return backdrop + svg.element("g", {"id": "chart"}, parts)


def chart_note(
    alert: AlertDef, note: str, theme: Theme, size: tuple[float, float], which: str = ""
) -> ChartDrawing:
    """A chart with nothing to draw yet: its title, and ``note`` in the middle.
    ``which`` is as for :func:`draw_chart`."""
    width, height = size
    middle = text_at(width / 2, height / 2, note, theme, theme.label_font_size, theme.text_color)
    return ChartDrawing(
        _drawing([*_title(alert.message, which, width, theme), middle], size, theme), 1
    )


def draw_chart(
    chart: Chart,
    theme: Theme,
    size: tuple[float, float],
    strip: float,
    page: int = 0,
    which: str = "",
) -> ChartDrawing:
    """Page ``page`` (from 0) of ``chart`` on a canvas of ``size``, leaving the bottom
    ``strip`` free for the banner and the keys. ``which`` says which of several alerts
    this is, when the keys lead to others. Output is deterministic, as for a page."""
    width, height = size
    left, right = MARGIN + LEFT, width - MARGIN - RIGHT
    lane = Box(left, TITLE_HEIGHT, right, TITLE_HEIGHT + LANE_HEIGHT)
    top = lane.bottom + GAP
    numbers = [_is_number(s, chart) for s in chart.strips]
    pages = _pages(numbers, height - strip - AXIS_HEIGHT - top) or [[]]
    page = min(max(page, 0), len(pages) - 1)
    heights, first = pages[page], sum(map(len, pages[:page]))
    bottom = top + sum(heights) + len(heights) * NAME_HEIGHT + max(len(heights) - 1, 0) * GAP
    whole = _Plot(Box(left, top, right, bottom), chart, theme)
    shades, marks = _event_marks(chart, whole)
    grid, times = _time_axis(whole)
    body = [*shades, *grid, *marks]
    y = top
    for i, tall in enumerate(heights, first):
        item, number = chart.strips[i], numbers[i]
        plot = _Plot(Box(left, y + NAME_HEIGHT, right, y + NAME_HEIGHT + tall), chart, theme)
        stretches = _stretches(item.ref, chart)
        latest = _latest(item, stretches, number)
        middle = y + NAME_HEIGHT / 2
        room = width - 2 * MARGIN - (len(latest) + 2) * theme.font_size * CHAR_WIDTH
        name = fit(_name(item, chart), room, theme.font_size)
        plain = (theme, theme.font_size, theme.text_color)
        # On the background, so that the lines behind don't cross the name.
        backed = svg.rect(0, y, width, NAME_HEIGHT, {"fill": theme.background})
        draw = _number_strip if number else _state_strip
        parts = [
            backed,
            text_at(MARGIN, middle, name, *plain, anchor="start"),
            text_at(width - MARGIN, middle, latest, *plain, anchor="end"),
            *draw(item, stretches, plot),
        ]
        body.append(svg.element("g", {}, parts))
        y += NAME_HEIGHT + tall + GAP
    paging = f"PAGE {page + 1}/{len(pages)}" if len(pages) > 1 else ""
    note = " · ".join(filter(None, (which, paging, _period(chart))))
    title = _title(chart.alert.message, note, width, theme)
    whole_chart = [*title, *_lane(_Plot(lane, chart, theme)), *body, *times]
    return ChartDrawing(_drawing(whole_chart, size, theme), len(pages))


def chart_document(
    drawing: ChartDrawing,
    alert: AlertDef,
    theme: Theme,
    target: Target,
    size: tuple[float, float],
    strip: Sequence[str] = (),
) -> str:
    """``drawing`` as a standalone SVG document, with what the bottom ``strip`` holds."""
    return document([drawing.svg, *strip], size, theme, target, {"data-chart": alert.id})
