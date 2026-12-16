from __future__ import annotations

import os
import re

ENTRY = ".gitlab-ci.yml"
KIT_FILE = ".gitlab/ci/common.yml"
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
                return None
            else:
                break
        return items or None
    return None


def kit_files(root: str) -> list[str]:
    block = BLOCK.search(read(root, ENTRY) or "")
    return [path.lstrip("/") for path in LOCAL.findall(block.group(0))] if block else []


def missing_stages(root: str, kit_file: str) -> tuple[str, list[str]] | None:
    needed = dict.fromkeys(stage for path in kit_files(root) for stage in STAGE.findall(read(root, path) or ""))
    for path in [ENTRY, *reversed([path.lstrip("/") for path in project_files(root, kit_file)])]:
        text = read(root, path) or ""
        listed = stages(BLOCK.sub("", text) if path == ENTRY else text)
        if listed is not None:
            lost = [stage for stage in needed if stage not in listed]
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


def aligned(root: str, path: str, kit_file: str) -> str:
    text = read(root, path) or ""
    lines = text.split("\n")
    listed = stages(text)
    needed = dict.fromkeys(stage for file in kit_files(root) for stage in STAGE.findall(read(root, file) or ""))
    lost = [stage for stage in needed if listed is not None and stage not in listed]
    if lost:
        start = next(index for index, line in enumerate(lines) if line.startswith("stages:"))
        if uncommented(lines[start][len("stages:"):]).strip():
            cut = len(uncommented(lines[start])) - 1
            lines[start] = lines[start][:cut].rstrip() + ", " + ", ".join(lost) + lines[start][cut:]
        else:
            last = start
            for index, line in enumerate(lines[start + 1:], start + 1):
                body = uncommented(line)
                if body.lstrip().startswith("-"):
                    last = index
                elif body.strip():
                    break
            indent = lines[last][:len(lines[last]) - len(lines[last].lstrip())]
            lines[last + 1:last + 1] = [f"{indent}- {stage}" for stage in lost]
    own = rules("\n".join(lines))
    kit = [item for item in rules(read(root, kit_file) or "") if plain(item) != ALWAYS]
    has_flow = bool(section("\n".join(lines), "workflow"))
    if has_flow and kit and [plain(item) for item in own[:len(kit)]] != [plain(item) for item in kit]:
        start = next(index for index, line in enumerate(lines) if line.rstrip() == "workflow:")
        if own:
            first = next(index for index, line in enumerate(lines[start:], start) if line == own[0][0])
            shift = len(own[0][0]) - len(own[0][0].lstrip()) - (len(kit[0][0]) - len(kit[0][0].lstrip()))
        else:
            first, shift = start + 1, 4 - (len(kit[0][0]) - len(kit[0][0].lstrip()))
            lines[first:first] = ["  rules:"]
            first += 1
        lines[first:first] = [" " * shift + line if shift >= 0 else line[-shift:] for item in kit for line in item]
    return "\n".join(lines)
