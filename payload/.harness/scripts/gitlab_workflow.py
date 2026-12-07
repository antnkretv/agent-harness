from __future__ import annotations

import os
import re

ENTRY = ".gitlab-ci.yml"
BLOCK = re.compile(r"# harness:begin core\n.*?# harness:end core\n?", re.S)
LOCAL = re.compile(r"^\s*-?\s*local:\s*['\"]?([^'\"\s#]+)", re.M)
ITEM = re.compile(r"^(\s*)-\s")
ALWAYS = "- when: always"


def read(root: str, path: str) -> str | None:
    try:
        with open(os.path.join(root, path), encoding="utf-8") as handle:
            return handle.read().replace("\r\n", "\n")
    except OSError:
        return None


def section(text: str, key: str) -> list[str]:
    lines, found = [], False
    for line in text.splitlines():
        if found and line[:1] not in ("", " ", "\t", "#"):
            break
        if found:
            lines.append(line)
        elif line.rstrip() == key + ":":
            found = True
    return lines if found else []


def rules(text: str) -> list[list[str]]:
    body = section(text, "workflow")
    start = next((index for index, line in enumerate(body) if line.strip() == "rules:"), None)
    if start is None:
        return []
    level = len(body[start]) - len(body[start].lstrip())
    items: list[list[str]] = []
    for line in body[start + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent <= level and not line.lstrip().startswith("-"):
            break
        found = ITEM.match(line)
        if found and (not items or len(found.group(1)) <= len(ITEM.match(items[0][0]).group(1))):
            items.append([line])
        elif items:
            items[-1].append(line)
    return items


def plain(item: list[str]) -> str:
    return " ".join(" ".join(item).split())


def shown(item: list[str]) -> str:
    cut = len(item[0]) - len(item[0].lstrip())
    return "\n".join(line[cut:] for line in item)


STAGE = re.compile(r"^\s+stage:\s*['\"]?([\w-]+)", re.M)


def uncommented(line: str) -> str:
    quote = ""
    for index, char in enumerate(line):
        if char in "'\"" and quote in ("", char):
            quote = "" if quote else char
        elif char == "#" and not quote and (index == 0 or line[index - 1] in " \t"):
            return line[:index].rstrip()
    return line.rstrip()


def unquoted(item: str) -> str:
    return item.strip().strip("'\"")


def stages(text: str) -> list[str] | None:
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if not line.startswith("stages:"):
            continue
        rest = uncommented(line[len("stages:"):]).strip()
        if rest:
            if not (rest.startswith("[") and rest.endswith("]")):
                return None
            items = [unquoted(item) for item in rest[1:-1].split(",") if item.strip()]
            return items or None
        items = []
        for following in lines[index + 1:]:
            body = uncommented(following)
            if not body.strip():
                continue
            if body.lstrip().startswith("-"):
                items.append(unquoted(body.lstrip()[1:]))
            elif body[:1] in (" ", "\t"):
                # Нечитаемую форму пропускаем: ложный отказ остановил бы конвейер проекта.
                return None
            else:
                break
        return items or None
    return None


def kit_files(root: str) -> list[str]:
    block = BLOCK.search(read(root, ENTRY) or "")
    return [path.lstrip("/") for path in LOCAL.findall(block.group(0))] if block else []


def missing_stages(root: str, kit_file: str) -> tuple[str, list[str]] | None:
    needed = {stage for path in kit_files(root) for stage in STAGE.findall(read(root, path) or "")}
    for path in [ENTRY, *reversed([path.lstrip("/") for path in project_files(root, kit_file)])]:
        text = read(root, path) or ""
        listed = stages(BLOCK.sub("", text) if path == ENTRY else text)
        if listed is not None:
            lost = sorted(needed - set(listed))
            return (path, lost) if lost else None
    return None


def project_files(root: str, kit_file: str) -> list[str]:
    text = read(root, ENTRY) or ""
    return [path for path in LOCAL.findall(BLOCK.sub("", text)) if path.lstrip("/") != kit_file]


def missing(root: str, kit_file: str) -> list[tuple[str, list[str]]]:
    kit = [item for item in rules(read(root, kit_file) or "") if plain(item) != ALWAYS]
    found = []
    for path in project_files(root, kit_file):
        own = rules(read(root, path.lstrip("/")) or "")
        if not section(read(root, path.lstrip("/")) or "", "workflow"):
            continue
        if [plain(item) for item in own[:len(kit)]] != [plain(item) for item in kit]:
            found.append((path.lstrip("/"), [shown(item) for item in kit]))
    return found
