"""Gate stack.node/diagnostic-integrity: a change does not switch diagnostics off."""

import re
from collections.abc import Iterator
from itertools import combinations
from pathlib import PurePosixPath
from typing import NamedTuple

from core.api import Finding, GateResult, context, process
from core.api.types import ApiError, GateInput

from ..messages import msg
from ..repo.files import GENERATED, SUFFIXES, folder, listed, marked, root, text, within
from .result import finding, result

_SOURCES = (*SUFFIXES, ".astro", ".vue", ".svelte")
_DIRECTIVE = re.compile(r"(?://|/\*+|<!--|^\s*\*)\s*(?:eslint-disable(?:-next-line|-line)?\b|@ts-(?:ignore|nocheck|expect-error)\b)"
                        r"|/\*+\s*eslint(?=\s)", re.MULTILINE)
_STRING = re.compile(r"""(["'`])(?:\\.|(?!\1)[^\\\n])*\1""")
_COMMENT = re.compile(r"""(["'`])(?:\\.|(?!\1).)*\1|//[^\n]*|/\*.*?\*/""", re.DOTALL)
_LEVEL = r"""\s*:\s*(?:\[\s*)?["']?(?P<level>off|warn|error|0|1|2)["']?(?=[\s,\]}])"""
_RULE = re.compile(rf"""["'](?P<name>[@\w/-]+)["']{_LEVEL}""")
_BARE_RULE = re.compile(rf"""(?<=[{{,\s])(?P<name>[a-z][\w$]*){_LEVEL}""")
_QUOTED = r"""(?:"[^"]*"|'[^']*'|`[^`]*`)"""
_LIST = rf"""\[(?:[^\[\]"'`]|{_QUOTED}|\[(?:[^\[\]"'`]|{_QUOTED})*\])*\]"""
_ITEM = re.compile(rf"{_QUOTED}|(?:\.\.\.)?[\w$.]+")
_FILES, _IGNORES = (re.compile(rf"\b{name}[\"']?\s*:\s*({_LIST}[^,}}\n]*|[^,}}\n]+)") for name in ("files", "ignores"))
_GLOBAL_IGNORES = re.compile(rf"\bglobalIgnores\(\s*({_LIST})")
_KEY = re.compile(r"""(?:\bfiles|\brules|\bplugins|\bsettings|\blanguageOptions|\blinterOptions|\bextends|\bprocessor|\blanguage)["']?\s*:|\.\.\.""")
_RULES = re.compile(r"\brules[\"']?\s*:\s*$")
_VARIABLE = re.compile(r"=\s*$")
_LEVELS = {"off": 0, "warn": 1, "error": 2, "0": 0, "1": 1, "2": 2}


class _Entry(NamedTuple):
    """Entry of a rule in the config, no files for all of them."""

    rule: str
    level: int
    files: list[str]
    ignores: list[str]
    placed: bool   # в rules объекта конфига, а не в переменной


def gate(input: GateInput) -> GateResult:
    here = set(listed("**"))
    return result(input["gate"], (found for path in input["files"]
                                  for found in (_findings if path in here else _gone)(input["gate"], path, input["base"])))


def _findings(gate: str, path: str, base: str) -> Iterator[Finding]:
    if path.endswith(_SOURCES):
        code = _STRING.sub("''", text(path))
        lines = [code.count("\n", 0, match.end()) + 1 for match in _DIRECTIVE.finditer(code)]
        if lines and not context.matching([path], GENERATED) and not marked(path, base):
            yield from (finding(gate, msg("node_directive"), path, line) for line in lines)
    if path.rpartition("/")[2].startswith("eslint") and path.endswith(SUFFIXES):
        now, before, directory = text(path), _former_config(path, base), folder(path)
        yield from (finding(gate, msg("node_rule_weaker", rule), path) for rule in _weaker(now, before, directory))
        hidden = sorted(_ignored(now, directory) - _ignored(before, directory)) if before else []
        if shown := next((file for file in hidden if not marked(within(directory, file), base)), None):
            yield finding(gate, msg("node_ignored", shown), path)


def _gone(gate: str, path: str, base: str) -> Iterator[Finding]:
    """Names a deleted config whose directory still has sources."""
    if path in _configs(folder(path)) and _before(path, base) and _sources(folder(path)) and not _moved(path, base):
        yield finding(gate, msg("node_config_gone"), path)


# Конфиг могли переименовать: eslint.config.js и eslint.config.mjs - один конфиг.
def _former_config(path: str, base: str) -> str:
    """Returns the text of a config at the base."""
    names = [path, *_configs(folder(path))] if path in _configs(folder(path)) else [path]
    return next(filter(None, (_before(name, base) for name in names)), "")


def _weaker(text: str, before: str, directory: str) -> list[str]:
    """Returns rules with a lower level than at the base for some files."""
    old, new = _entries(before), _entries(text)
    names = {entry.rule for entry in new}
    known, unknown = _places([*old, *new], directory)
    weaker = {entry.rule for entry in new if not entry.placed and _spread(entry, old, new)}
    kept = {_former(name, {entry.rule for entry in old}, names) for name in names}
    weaker |= {entry.rule for entry in old if entry.placed and entry.level == _LEVELS["error"] and entry.rule not in kept}
    sources = _sources(directory)
    for name in names:
        former = _former(name, {entry.rule for entry in old}, names)
        spared = {mask for entry in old if entry.rule == former for mask in entry.ignores}
        fresh = {mask for entry in new if entry.rule == name for mask in entry.ignores if mask not in spared and _matching(sources, mask)}
        for place in _around(known, unknown, [*(entry for entry in old if entry.rule == former), *(entry for entry in new if entry.rule == name)]):
            was, now = _level(old, former, place), _level(new, name, place)
            if now is None and was and place & fresh or now is not None and now < (1 if was is None else was):
                weaker.add(name)
    return sorted(weaker)


# Маска каталога скрывает все, что в нем лежит.
def _ignored(text: str, directory: str) -> set[str]:
    """Returns sources that ignores without other fields hide from every rule."""
    code = _uncommented(text)
    lists = [found[1] for found in _GLOBAL_IGNORES.finditer(code)]
    for found in _IGNORES.finditer(code):
        start = _opening(code, found.start())
        # Такое же поле бывает у параметров правила.
        if not _KEY.search(_IGNORES.sub("", _block(code, start))) and not _RULES.search(code[:max(_opening(code, start), 0)]):
            lists.append(found[1])
    sources, hidden = _sources(directory), set[str]()
    for mask in (mask for value in lists for mask in _values(value)):
        name = mask.removeprefix("!").rstrip("/")
        matched = {path for one in (name, f"{name}/**") for path in _matching(sources, one) or []}
        hidden = hidden - matched if mask.startswith("!") else hidden | matched
    return hidden


def _configs(directory: str) -> list[str]:
    return [within(directory, f"eslint.config{suffix}") for suffix in SUFFIXES]


def _before(path: str, base: str) -> str:
    """Returns the text of a file at the base, nothing for a new file."""
    done = process.run(["git", "show", f"{base}:./{path}"], cwd=str(root()))
    return done["output"] if done["exitCode"] == 0 else ""


def _sources(directory: str) -> list[str]:
    """Returns written sources of a directory by their paths from it, without configs of tools and declarations."""
    files = [path for path in listed(within(directory, "**"))
             if path.endswith(_SOURCES) and not path.endswith(".d.ts") and ".config." not in path.rpartition("/")[2]]
    generated = set(context.matching(files, GENERATED))
    return [PurePosixPath(path).relative_to(directory).as_posix() for path in files if path not in generated]


def _moved(path: str, base: str) -> bool:
    """Tells whether the change gives the directory of a deleted config another one, in it, above or below."""
    place = PurePosixPath(folder(path))
    others = [other for other in listed("**") if other in _configs(folder(other))]
    return any(folder(other) == str(place) or (place.is_relative_to(folder(other)) or PurePosixPath(folder(other)).is_relative_to(place))
               and text(other) != _before(other, base) for other in others)


def _entries(text: str) -> list[_Entry]:
    code = _uncommented(text)
    found = []
    for match in sorted((*_RULE.finditer(code), *_BARE_RULE.finditer(code)), key=lambda match: match.start()):
        if code[:match.start()].rstrip()[-1:] not in ("{", ","):   # ветвь условия, а не поле
            continue
        start = _opening(code, match.start())
        placed = bool(_RULES.search(code[:max(start, 0)]))
        # Без кавычек так же выглядит любое поле, правило выдает только его место.
        if match.re is _BARE_RULE and not placed and not (match["level"].isalpha() and _VARIABLE.search(code[:max(start, 0)])):
            continue
        block = _block(code, _opening(code, start))
        found.append(_Entry(match["name"], _LEVELS[match["level"]], _masks(_FILES, block), _masks(_IGNORES, block), placed))
    return found


# Файлы с одним набором масок для правил одинаковы. Маска, под которую файлов пока нет, - тоже место.
def _places(entries: list[_Entry], directory: str) -> tuple[set[frozenset[str]], set[str]]:
    """Returns the sets of masks that files of the config match, and the masks whose files are unknown."""
    files = [PurePosixPath(path).relative_to(directory).as_posix() for path in listed(within(directory, "**"))]
    named = {mask for entry in entries for mask in (*entry.files, *entry.ignores)}
    matched = {mask: set(found) for mask in named if (found := _matching(files, mask)) is not None}
    known = {frozenset(), *(frozenset(mask for mask in matched if file in matched[mask]) for file in files),
             *(frozenset(other for other in matched if _inside(mask, other)) for mask in matched)}
    return known, named - matched.keys()


# Где применяется переменная, по тексту не узнать, поэтому новая запись в ней ослабляет правило, если оно не было так же
# ослаблено везде.
def _spread(entry: _Entry, old: list[_Entry], new: list[_Entry]) -> bool:
    """Tells whether an entry of a variable makes a rule weaker than at the base."""
    former = _former(entry.rule, {item.rule for item in old}, {item.rule for item in new})
    were, are = ([item for item in entries if item.rule == name] for entries, name in ((old, former), (new, entry.rule)))
    known, given = (sum(not item.placed and item.level <= entry.level for item in entries) for entries in (were, are))
    everywhere = any(item.placed and item.level <= entry.level and not item.files and not item.ignores for item in were)
    stricter = any(item.level > entry.level for item in were)
    return given > known and (stricter or entry.level == 0 and not everywhere)


# Плагин могли подключить под другим именем: такое правило - прежнее, если его старого имени больше нет.
def _former(name: str, old: set[str], new: set[str]) -> str:
    """Returns the name of a rule at the base."""
    if name in old:
        return name
    return next((rule for rule in sorted(old - new) if rule.rpartition("/")[2] == name.rpartition("/")[2]), name)


def _matching(files: list[str], mask: str) -> list[str] | None:
    """Returns files of a mask, nothing when the text does not tell them."""
    try:
        return None if mask.startswith("=") else context.matching(files, [mask])
    except ApiError:
        return None


# Файлы переменной и маски, которую ядро не разбирает, могут лежать в любом месте, поэтому берутся все сочетания таких масок,
# кроме масок из разных каталогов.
# У одного правила их единицы. Когда больше десяти, полный перебор не закончится: берутся сочетания до трех и все сразу.
def _around(known: set[frozenset[str]], unknown: set[str], entries: list[_Entry]) -> set[frozenset[str]]:
    """Returns the sets of masks that may decide the level of one rule."""
    masks = {mask for entry in entries for mask in (*entry.files, *entry.ignores)}
    around = [frozenset(other for other in masks if _inside(mask, other)) for mask in sorted(masks & unknown)]
    sizes = range(len(around) + 1) if len(around) <= 10 else (0, 1, 2, 3, len(around))
    extras = {frozenset[str]().union(*extra) for size in sizes for extra in combinations(around, size)}
    found = {place | extra for place in {place & masks for place in known} for extra in extras}
    return {place for place in found if not any(_apart(*pair) for pair in combinations(place, 2))}


# В ESLint действует последняя подходящая запись.
def _level(entries: list[_Entry], rule: str, place: frozenset[str]) -> int | None:
    """Returns the level of a rule for files that match these masks, nothing without an entry."""
    return next((entry.level for entry in reversed(entries) if entry.rule == rule and entry.placed
                 and (not entry.files or place.intersection(entry.files)) and not place.intersection(entry.ignores)), None)


def _uncommented(text: str) -> str:
    return _COMMENT.sub(lambda found: found[0] if found[1] else " " * len(found[0]), text)


def _opening(code: str, position: int) -> int:
    """Returns the brace that opens the object around a position."""
    depth = 0
    for index in range(position - 1, -1, -1):
        depth += (code[index] == "}") - (code[index] == "{")
        if depth < 0:
            return index
    return -1


def _block(code: str, start: int) -> str:
    """Returns the object that a brace opens, empty without the brace."""
    if start < 0:
        return ""
    depth, end = 0, start
    for end in range(start, len(code)):
        depth += (code[end] == "{") - (code[end] == "}")
        if depth == 0:
            break
    return code[start:end]


def _values(value: str) -> list[str]:
    return [item.strip("\"'`") if item[0] in "\"'`" and "${" not in item else f"={item}"
            for item in (_ITEM.findall(value) if value[0] in "[\"'`" else [value.strip()])]


# Переменную, выражение и шаблон с подстановкой по тексту не вычислить: знак = впереди отличает их от маски.
def _masks(key: re.Pattern[str], block: str) -> list[str]:
    """Returns file masks under a key of a config object."""
    return [mask for value in key.findall(block) for mask in _values(value)]


def _inside(mask: str, old: str) -> bool:
    """Tells whether a mask is the old one or names a part of its directory."""
    directory, deep, rest = old.partition("**")
    return mask == old or bool(deep) and mask.startswith(directory) and (rest in ("", "/*") or mask.endswith(rest))


def _apart(one: str, other: str) -> bool:
    """Tells whether masks name different directories, which the text of a variable does not tell."""
    if one.startswith("=") or other.startswith("="):
        return False
    starts = [re.split(r"[*?\[{(!\\]", mask.removeprefix("./"), maxsplit=1)[0] for mask in (one, other)]
    return not (starts[0].startswith(starts[1]) or starts[1].startswith(starts[0]))
