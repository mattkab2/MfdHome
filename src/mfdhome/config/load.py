"""Reading YAML config files from disk."""

from __future__ import annotations

import logging
import re
import textwrap
from collections.abc import Collection, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.error import MarkedYAMLError

from mfdhome.config.build import (
    Alerts,
    Defs,
    build_alerts,
    build_defs,
    build_displays,
    build_page,
    validate,
)
from mfdhome.config.errors import ConfigError, Issue, Issues
from mfdhome.config.schema import (
    AlertsModel,
    DefsModel,
    DisplaysModel,
    PageModel,
    ScenarioModel,
    ScenarioStepModel,
)
from mfdhome.mfd.display import Display
from mfdhome.model.page import Page, TextElement
from mfdhome.model.state import EntityState
from mfdhome.sources.fixture import load_fixture
from mfdhome.sources.scenario import Button, Expectation, Scenario, Step
from mfdhome.themes.builtin import CUES, THEMES
from mfdhome.themes.theme import Attention, AttentionKind, Theme

logger = logging.getLogger(__name__)

DEFS_FILE = "defs.yaml"
ALERTS_FILE = "alerts.yaml"
DISPLAYS_FILE = "displays.yaml"
PAGES_DIR = "pages"
#: A page file's name (its id), as any id.
PAGE_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")


#: The stand-in page (see :func:`stand_in_config`): its canvas, and how many lines of
#: problems it lists, of how many characters (at the label font size).
STAND_IN_CANVAS = (1000.0, 600.0)
STAND_IN_LINES = 15
STAND_IN_CHARS = 74


@dataclass(frozen=True)
class Config:
    """A loaded config directory. ``problem`` is set only on the stand-in served
    while the directory doesn't load (:func:`stand_in_config`)."""

    defs: Defs
    pages: Mapping[str, Page]
    alerts: Alerts = field(default_factory=Alerts)
    displays: Mapping[str, Display] = field(default_factory=dict)
    problem: ConfigError | None = None

    def theme(self, display_id: str) -> Theme:
        """A display's theme, in the house's colors (``style: themes``) and with the
        display's own ``attention``, if set. A panel shows still images, so an
        animated cue becomes the ring."""
        display = self.displays[display_id]
        theme = self.defs.style.themes[display.theme]
        if display.panel is not None and theme.attention.animated:
            return replace(theme, attention=Attention(AttentionKind.RING))
        if display.attention is None:
            return theme
        return replace(theme, attention=CUES[display.attention])


def _plain(node: Any) -> Any:
    """Convert ruamel round-trip nodes to plain dicts, lists, str, int and float."""
    if isinstance(node, Mapping):
        return {str(k): _plain(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_plain(v) for v in node]
    if isinstance(node, bool) or node is None:
        return node
    if isinstance(node, str):
        return str(node)
    if isinstance(node, int):
        return int(node)
    if isinstance(node, float):
        return float(node)
    return node


def _read(path: Path, text: str | None = None) -> Any:
    """Parse YAML 1.2 with line info, from ``text`` if given instead of the file.
    Syntax errors become a ``ConfigError``."""
    yaml = YAML(typ="rt")
    try:
        return yaml.load(path.read_text(encoding="utf-8") if text is None else text)
    except MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        line = None if mark is None else mark.line + 1
        raise ConfigError([Issue(path, line, "", exc.problem or str(exc))]) from exc


def load_defs(path: str | Path) -> Defs:
    """Load a shared defs file (thresholds, maps, conditions, ``stale_after`` and
    ``average``)."""
    path = Path(path)
    tree = _read(path)
    issues = Issues(path, tree)
    model = validate(DefsModel, _plain(tree) or {}, (), issues)
    issues.raise_if_any()
    assert model is not None
    defs = build_defs(model, issues, prefix=())
    issues.raise_if_any()
    return defs


def load_alerts(path: str | Path, defs: Defs | None = None) -> Alerts:
    """Load an alerts file (``systems``, ``alerts`` and ``log``)."""
    path = Path(path)
    tree = _read(path)
    issues = Issues(path, tree)
    model = validate(AlertsModel, _plain(tree) or {}, (), issues)
    issues.raise_if_any()
    assert model is not None
    alerts = build_alerts(model, defs or Defs(), issues)
    issues.raise_if_any()
    return alerts


def load_page(
    path: str | Path,
    defs: Defs | None = None,
    alerts: Alerts | None = None,
    text: str | None = None,
) -> Page:
    """Load and validate one page file against shared ``defs`` and ``alerts``, or
    ``text`` as if the file held it."""
    path = Path(path)
    tree = _read(path, text)
    issues = Issues(path, tree)
    if not PAGE_ID.fullmatch(path.stem):
        issues.add(
            (),
            f"the file name {path.stem!r} is the page id: use letters, digits, '_', '.' "
            "or '-', starting with a letter or '_'",
        )
    model = validate(PageModel, _plain(tree) or {}, (), issues)
    issues.raise_if_any()
    assert model is not None
    page = build_page(path.stem, model, defs or Defs(), issues, alerts)
    issues.raise_if_any()
    logger.debug("loaded page %s from %s", page.id, path)
    return page


def load_shared(directory: Path) -> tuple[Defs, Alerts]:
    """Load a config directory's ``defs.yaml`` and ``alerts.yaml`` (both optional)."""
    defs_path, alerts_path = directory / DEFS_FILE, directory / ALERTS_FILE
    defs = load_defs(defs_path) if defs_path.exists() else Defs()
    return defs, load_alerts(alerts_path, defs) if alerts_path.exists() else Alerts()


def load_config(directory: str | Path) -> Config:
    """Load ``defs.yaml``, ``alerts.yaml`` and ``displays.yaml`` (all optional) and
    ``pages/*.yaml``.

    Problems in all page files are collected and raised together.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise ConfigError([Issue(directory, None, "", "no such config directory")])
    defs, alerts = load_shared(directory)
    pages: dict[str, Page] = {}
    problems: list[Issue] = []
    for path in sorted((directory / PAGES_DIR).glob("*.yaml")):
        try:
            page = load_page(path, defs, alerts)
        except ConfigError as exc:
            problems.extend(exc.issues)
            continue
        pages[page.id] = page  # ids are file names: never twice
    if problems:
        raise ConfigError(problems)
    displays_path = directory / DISPLAYS_FILE
    themes = defs.style.themes
    displays = load_displays(displays_path, pages.keys(), themes) if displays_path.exists() else {}
    return Config(defs, pages, alerts, displays)


def load_displays(
    path: str | Path,
    page_ids: Collection[str] | None = None,
    themes: Mapping[str, Theme] = THEMES,
) -> dict[str, Display]:
    """Load a displays file; every theme and page it names must exist (with
    ``page_ids`` ``None``, any page it names will do). An e-paper display's
    theme is checked in ``themes``' colors (the house's)."""
    path = Path(path)
    tree = _read(path)
    issues = Issues(path, tree)
    model = validate(DisplaysModel, _plain(tree) or {}, (), issues)
    issues.raise_if_any()
    assert model is not None
    if page_ids is None:
        page_ids = {
            page
            for d in model.displays.values()
            for page in (d.home, d.alerts_page, *d.pages)
            if page is not None
        }
    displays = build_displays(model, page_ids, issues, themes)
    issues.raise_if_any()
    return displays


def stand_in_config(directory: str | Path, error: ConfigError) -> Config:
    """What to serve while ``directory`` doesn't load: its displays, every page
    they name showing ``error``'s problems, no alerts. Its ``problem`` is ``error``.

    Without a displays file that loads by itself there are no displays.
    """
    directory = Path(directory)
    displays: dict[str, Display] = {}
    path = directory / DISPLAYS_FILE
    if path.is_file():
        with suppress(ConfigError):  # reported once the pages load
            displays = load_displays(path)
    page = _problem_page(error, directory)
    pages = {p: replace(page, id=p) for d in displays.values() for p in d.pages}
    return Config(Defs(), pages, Alerts(), displays, problem=error)


def _problem_page(error: ConfigError, directory: Path) -> Page:
    """A page listing ``error``'s problems, with file paths relative to ``directory``."""
    lines = []
    for issue in error.issues:
        if issue.path.is_relative_to(directory):
            issue = replace(issue, path=issue.path.relative_to(directory))
        for part in str(issue).splitlines():
            lines += textwrap.wrap(part, STAND_IN_CHARS, subsequent_indent="    ") or [""]
    if len(lines) > STAND_IN_LINES:
        more = len(lines) - STAND_IN_LINES + 1
        lines = [*lines[: STAND_IN_LINES - 1], f"... {more} more lines in the server log"]
    heading = [
        TextElement("heading", (500, 70), "CONFIG ERROR"),
        TextElement("note", (500, 104), "SHOWN UNTIL THE CONFIG LOADS"),
    ]
    listed = [
        TextElement(f"problem-{i}", (50, 160 + 26 * i), line, "start")
        for i, line in enumerate(lines)
    ]
    return Page("error", "", *STAND_IN_CANVAS, tuple(heading + listed))  # its own heading


def load_scenario(path: str | Path) -> Scenario:
    """Load a scenario file (``serve --scenario``): a starting states file and timed steps."""
    path = Path(path)
    tree = _read(path)
    issues = Issues(path, tree)
    model = validate(ScenarioModel, _plain(tree) or {}, (), issues)
    issues.raise_if_any()
    assert model is not None
    base = {}
    if model.states is not None:
        states_path = path.parent / model.states
        try:
            base = dict(load_fixture(states_path))
        except (OSError, ValueError) as exc:
            message = f"cannot read {states_path}: {exc}"
            raise ConfigError([Issue(path, None, "states", message)]) from exc
    steps = tuple(sorted((_step(s) for s in model.steps), key=lambda step: step.at))
    expect = tuple(
        sorted(
            (
                Expectation(
                    e.at,
                    None if e.lit is None else frozenset(e.lit),
                    frozenset(e.includes),
                    e.banner,
                    "banner" in e.model_fields_set,
                )
                for e in model.expect
            ),
            key=lambda e: e.at,
        )
    )
    actions = {
        name: Button(
            a.label or name.replace("_", " ").upper(),
            tuple(sorted((_step(s) for s in a.steps), key=lambda step: step.at)),
        )
        for name, a in model.actions.items()
    }
    return Scenario(base, steps, model.loop, expect, actions)


def _step(s: ScenarioStepModel) -> Step:
    return Step(
        s.at,
        {e: EntityState(v.state, dict(v.attributes or {})) for e, v in s.set.items()},
        frozenset(s.remove),
        s.connected,
        frozenset(e for e, v in s.set.items() if v.attributes is None),
        tuple(s.ack) if isinstance(s.ack, list) else s.ack,
        s.by,
        s.caption,
        s.advance,
    )
