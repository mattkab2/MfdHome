"""The config reference keeps up with the config format: every key the schema
accepts, every symbol type and every channel appears in the docs' code."""

import inspect
import re
from pathlib import Path

import pytest
from pydantic import BaseModel

import mfdhome.config.schema as schema
from mfdhome.symbols.registry import REGISTRY

DOCS = Path(__file__).parent.parent / "docs"


def code_words() -> set[str]:
    """Every word in the reference's code blocks and inline code."""
    files = [*sorted((DOCS / "config").glob("*.md")), DOCS / "scenarios.md"]
    text = "".join(path.read_text() for path in files)
    code = re.findall(r"```.*?```", text, re.S) + re.findall(r"`[^`\n]+`", text)
    return set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", " ".join(code)))


def schema_keys() -> list[tuple[str, str]]:
    """(key, model) for every field of every config model, but ``TermModel.use``: it
    holds a condition's name internally, and the config rejects it as a key."""
    return [
        (info.alias or field, name)
        for name, model in inspect.getmembers(schema, inspect.isclass)
        if issubclass(model, BaseModel) and model.__module__ == schema.__name__
        for field, info in model.model_fields.items()
        if (name, field) != ("TermModel", "use")
    ]


WORDS = code_words()


@pytest.mark.parametrize(("key", "model"), schema_keys(), ids=lambda v: str(v))
def test_every_config_key_is_documented(key: str, model: str) -> None:
    assert key in WORDS, f"{model}.{key} is not in docs/config/"


@pytest.mark.parametrize("symbol", sorted(REGISTRY))
def test_every_symbol_and_channel_is_documented(symbol: str) -> None:
    assert symbol in WORDS, f"symbol type {symbol} is not documented"
    for channel in REGISTRY[symbol].channels:
        assert channel in WORDS, f"{symbol} channel {channel} is not documented"
