"""Descriptions and docstrings say in one phrase what a thing is."""

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[2] / "src"
WORDS = 8


# Свойство схемы с именем description - объект, а не текст.
def descriptions(node: Any) -> Iterator[str]:
    """Returns texts of description keys."""
    if isinstance(node, dict):
        yield from (value for key, value in node.items() if key == "description" and isinstance(value, str))
        node = list(node.values())
    if isinstance(node, list):
        for item in node:
            yield from descriptions(item)


def declared() -> Iterator[tuple[Path, str]]:
    """Returns descriptions of declarations, schemas and headers of step contracts with their files."""
    from core.lib import yaml

    for path in sorted(SRC.rglob("*")):
        if path.suffix == ".json":
            yield from ((path, text) for text in descriptions(json.loads(path.read_text(encoding="utf-8"))))
        elif path.name in ("workflow.yaml", "stage.yaml"):
            yield from ((path, text) for text in descriptions(yaml.load(path.read_text(encoding="utf-8"))))
        elif path.parent.name == "contracts" and path.suffix == ".md":
            header = path.read_text(encoding="utf-8").split("---\n")[1]
            yield from ((path, text) for text in descriptions(yaml.load(header)))


def docstrings() -> Iterator[tuple[Path, str]]:
    """Returns docstrings of files, classes, functions and constants with their files."""
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                yield path, node.value.value


def test_texts_are_one_phrase_and_descriptions_are_short():
    short, long = list(declared()), list(docstrings())
    assert short and long
    assert not [f"{path.relative_to(SRC).as_posix()}: {text}" for path, text in short + long
                if re.search(r"[;\n]|[.!?]\s", text)]
    assert not [f"{path.relative_to(SRC).as_posix()}: {text}" for path, text in short if len(text.split()) > WORDS]
