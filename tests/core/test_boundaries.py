"""Boundaries of the kit: a lower layer neither imports nor names an upper one. Names come from the release itself."""

import ast
import json
import re
import sys
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest

from core.lib import yaml

SRC = Path(__file__).resolve().parents[2] / "src"
PARTS = json.loads((SRC / "kit.json").read_text(encoding="utf-8"))["parts"]
TEXTS = {".py", ".json", ".env", ".md", ".yaml"}

# Names that are also ordinary words in a layer, and what they mean there.
CORE_WORDS = {
    "git": "the program and the repository it keeps",
    "release": "a release of the kit",
    "tools": "programs in the machine cache and their section in an extension",
    "linux": "the platform in kit.json",
    "node": "a node of a config or YAML tree",
    "docs": "the path of the kit documentation",
}
ENGINE_WORDS = {
    "git": "the module core.context.git and the .gitignore file",
    "release": "a release of the kit",
    "docs": "documents of the project in the registry",
    "reply": "the event human.reply",
    "accept": "the command ah workflow accept",
}
# A string that is exactly a name would look up a module, so each one is listed with its file.
CORE_STRINGS = {
    ("core/context/git.py", "git"),              # program
    ("core/process.py", "tools"),                # cache directory
    ("core/install/release.py", "linux"),        # platform
    ("core/schemas/kit.schema.json", "linux"),   # platform
    ("core/schemas/extension.schema.json", "tools"),  # section of an extension
}


def read(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"))


MODULES = {path.parent.name: read(path) for path in SRC.glob("modules/*/module.json")}
EXTENSIONS = {path.parent.name: read(path) for path in SRC.glob("modules/*/extensions/*/extension.json")}
WORKFLOWS = {path.parent.name: read(path) for path in SRC.glob("workflows/*/workflow.yaml")}


def upper_names() -> set[str]:
    """Names of modules, extensions and workflows, programs of agents, labels, names of gates and steps with a hyphen."""
    owners = [*MODULES.values(), *EXTENSIONS.values(), *WORKFLOWS.values()]
    inner = {name for owner in owners for name in owner.get("gates", {})}
    inner |= {step["id"] for workflow in WORKFLOWS.values() for step in workflow["steps"]}
    return {*MODULES, *EXTENSIONS, *WORKFLOWS, *(name for name in inner if "-" in name),
            *(label for owner in owners for label in owner.get("labels", [])),
            *filter(None, (owner.get("capabilities", {}).get("cli") for owner in EXTENSIONS.values()))}


def part_names() -> set[str]:
    """Names of parts, first words of their commands and their config sections."""
    names = set(PARTS)
    for part in PARTS:
        names |= {command.partition(" ")[0] for command in read(SRC / part / "commands.json")["commands"]}
        names |= set(read(SRC / part / "schemas" / "config.schema.json")["properties"])
    return names


def qualified() -> re.Pattern[str]:
    """Names like <module>.<action>, which an ordinary word does not have."""
    names = {f"{module}.{name}" for module, data in MODULES.items() for key in ("actions", "settings")
             for name in data.get(key, {})} | {data["id"] for data in EXTENSIONS.values()}
    return re.compile(rf"(?<![\w.-])(?:{'|'.join(map(re.escape, names))})(?![\w-])")


def named(text: str, names: set[str]) -> set[str]:
    """Finds names in a text as whole words; for a product neither the case nor the separator matters."""
    return {name for name in names if pattern(name).search(text)}


@cache
def pattern(name: str) -> re.Pattern[str]:
    form = re.escape(name).replace(r"\-", "[-_ ]?") if name in EXTENSIONS else re.escape(name)
    return re.compile(rf"(?<![a-z0-9]){form}(?![a-z0-9])", re.IGNORECASE)


def strings(path: Path) -> Iterator[str]:
    """Returns string constants of Python code and strings and keys of JSON."""
    if path.suffix == ".py":
        yield from (node.value for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                    if isinstance(node, ast.Constant) and isinstance(node.value, str))
    elif path.suffix == ".json":
        found = [read(path)]
        while found:
            item = found.pop()
            if isinstance(item, str):
                yield item
            elif isinstance(item, dict):
                found += [*item, *item.values()]
            elif isinstance(item, list):
                found += item


def files(directory: str) -> list[Path]:
    return sorted(path for path in (SRC / directory).rglob("*") if path.suffix in TEXTS)


def leaks(directory: str, names: set[str], words: dict[str, str], allowed: set[tuple[str, str]]) -> list[str]:
    """Returns foreign names in the files of a layer."""
    found = []
    full = qualified()
    for path in files(directory):
        name = path.relative_to(SRC).as_posix()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            found += [f"{name}:{number}: {word}" for word in (*sorted(named(line, names - words.keys())), *full.findall(line))]
        found += [f"{name}: string {text!r}" for text in sorted(set(strings(path)) & words.keys())
                  if (name, text) not in allowed]
    return found


def test_core_names_no_part_module_extension_or_workflow():
    assert not leaks("core", upper_names() | part_names(), CORE_WORDS, CORE_STRINGS)


@pytest.mark.parametrize("part", PARTS)
def test_part_names_no_module_extension_or_workflow(part):
    assert not leaks(part, upper_names(), ENGINE_WORDS, set())


def test_ordinary_words_are_still_used():
    for directory, words in (("core", CORE_WORDS), *((part, ENGINE_WORDS) for part in PARTS)):
        text = "\n".join(path.read_text(encoding="utf-8") for path in files(directory))
        assert named(text, set(words)) == set(words)
    assert {pair for pair in CORE_STRINGS if pair[1] in strings(SRC / pair[0])} == CORE_STRINGS


@pytest.mark.parametrize("text, found", [
    ('config.get("agents")', {"agents"}),
    ("# событие develop/review.verdict", {"develop", "review"}),
    ("Return the GitHub token", {"github"}),
    ("Claude Code or claude_code", {"claude", "claude-code"}),
    ("requirements-traced checks the quotes", {"requirements-traced"}),
    ("the agent replans and the reviewer developed a planned release", {"release"}),
])
def test_names_are_told_from_ordinary_words(text, found):
    assert named(text, upper_names()) == found


def imports(path: Path) -> Iterator[str]:
    """Returns modules a file imports by absolute names; relative imports become absolute."""
    package = path.relative_to(SRC).parent.parts
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) + 1 - node.level] if node.level else ()
            root = ".".join((*base, *filter(None, [node.module])))
            yield from (f"{root}.{alias.name}" for alias in node.names)


def allowed_imports(path: Path) -> tuple[str, ...]:
    layer, owner = path.relative_to(SRC).parts[:2]
    if layer == "core":
        return ("core.",)
    if layer in PARTS:
        return ("core.", f"{layer}.")
    return ("core.api.", *(f"{part}.api." for part in PARTS), f"{layer}.{owner}.")


def test_imports_go_down():
    layers = ("core", *PARTS, "modules", "workflows")
    wrong = [f"{path.relative_to(SRC).as_posix()}: {name}" for layer in layers for path in files(layer)
             if path.suffix == ".py" for name in imports(path)
             if name.partition(".")[0] in layers and not name.startswith(allowed_imports(path))]
    assert not wrong


def test_third_party_library_is_imported_only_by_its_wrapper():
    known = {"core", *PARTS, "modules", "workflows", *sys.stdlib_module_names}
    # Модуль импортирует <часть>.api и тогда, когда самой части в дереве нет.
    found = {path.relative_to(SRC).as_posix() for path in SRC.rglob("*.py") for name in imports(path)
             if name.partition(".")[0] not in known and ".api." not in name}
    assert found == {"core/lib/yaml.py"}
