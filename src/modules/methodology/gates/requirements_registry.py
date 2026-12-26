"""Gate methodology/requirements-registry: rows of the requirements registry follow the files of the diff."""

import re
from collections.abc import Iterator
from itertools import product
from os.path import lexists
from pathlib import Path
from posixpath import dirname, join, normpath

from core.api import Finding, GateResult, context, process
from core.api.types import ApiError, GateInput

from ..messages import msg

_LINK = re.compile(r"\]\(\s*<?(?!\w+:)([^)\s#<>]+)[^)]*\)")
_NAME = re.compile(r"(?:[\w./-]|\{[\w./,-]+\})+")


def gate(input: GateInput) -> GateResult:
    found = list(_findings(input))
    return {"gate": input["gate"], "status": "failure", "findings": found} if found else {"gate": input["gate"], "status": "success"}


def _findings(input: GateInput) -> Iterator[Finding]:
    registry = input["params"]["registry"]
    top = Path(_git("rev-parse", "--show-toplevel").removesuffix("\n"))
    known = " blob " in _git("ls-tree", "--full-tree", input["base"], registry)
    if not (top / registry).is_file():
        if not known:
            raise ApiError(msg("requirements_registry_absent", registry))
        yield {"ruleId": input["gate"], "message": {"text": msg("requirements_registry_gone", registry)}}
        return
    gone = [path for path in input["files"] if not lexists(top / path)]
    if not gone:
        return
    kept = [path for path in context.files(["**"]) if path not in gone]
    # Реестр, которого на базе нет, мог переехать: прежние строки - в удаленных файлах того же вида.
    sources = [registry] if known else [path for path in gone if Path(path).suffix == Path(registry).suffix]
    before = {_row(line) for path in sources for line in _git("show", f"{input['base']}:{path}").splitlines()}
    for number, line in enumerate((top / registry).read_text(encoding="utf-8").splitlines(), 1):
        if not line.startswith("|") or _row(line) not in before:
            continue
        lost = _lost(line, dirname(registry), gone, kept)
        for path in gone:
            if path in lost:
                yield {"ruleId": input["gate"], "message": {"text": msg("requirement_file_gone", path)}, "locations": [
                    {"physicalLocation": {"artifactLocation": {"uri": registry}, "region": {"startLine": number}}}]}


def _git(*args: str) -> str:
    """Returns the output of git, which has to succeed."""
    done = process.run(["git", *args])
    if done["exitCode"]:
        raise ApiError(msg("methodology_git_failed", args[0], done["output"].strip()))
    return done["output"]


def _row(line: str) -> str:
    """Returns a row without the alignment of its cells."""
    return " ".join(line.split())


def _lost(line: str, directory: str, gone: list[str], kept: list[str]) -> set[str]:
    """Returns removed files that a row names."""
    text, links = _parsed(line)
    lost = set()
    for listed in (name.rstrip(".") for name in _NAME.findall(text)):
        # Слово текста без "/" и точки - не файл, пока оно не в обратных кавычках.
        if not {"/", "."} & {*listed} and f"`{listed}`" not in text:
            continue
        for name in _names(listed):
            if name.startswith(("./", "../", "/")):
                links.append(name)
            else:
                lost.update(_ending(name, gone, kept))
    return lost.union({normpath(join(directory, link)).lstrip("/") for link in links}.intersection(gone))


# Подпись уходит вместе со ссылкой: одноименный файл в другом месте она не называет. Картинка в подписи стоит левее, ее
# адрес берется раньше.
def _parsed(line: str) -> tuple[str, list[str]]:
    """Returns the text of a row without its links, and the addresses of the links."""
    links = []
    while link := _LINK.search(line):
        links.append(link[1])
        start, depth = link.start(), 1
        while start and depth:
            start -= 1
            depth += {"]": 1, "[": -1}.get(line[start], 0)
        line = f"{line[:link.start() if depth else start]} {line[link.end():]}"
    return line, links


def _names(listed: str) -> Iterator[str]:
    """Yields every name that a name with lists in braces stands for."""
    parts = re.split(r"[{}]", listed)
    return map("".join, product(*(part.split(",") if number % 2 else [part] for number, part in enumerate(parts))))


# По концу пути строка находит и переехавший файл.
def _ending(name: str, gone: list[str], kept: list[str]) -> list[str]:
    """Returns removed files with a full path, or with its end that no kept file has."""
    masks = [f"**/{name}"]
    found = context.matching(gone, masks)
    return [path for path in found if path == name] if found and context.matching(kept, masks) else found
