from __future__ import annotations

import json
import os
from typing import NamedTuple

from .resources import BLOCK_MARKERS, HASH_MARKERS, PROJECT_BLOCK


def merge_json(base, extra):
    if isinstance(base, dict) and isinstance(extra, dict):
        merged = dict(base)
        for key, value in extra.items():
            merged[key] = merge_json(merged[key], value) if key in merged else value
        return merged
    if isinstance(base, list) and isinstance(extra, list):
        merged = list(base)
        for value in extra:
            key = value["id"] if keyed(value) else None
            same = next((index for index, item in enumerate(merged) if key is not None and keyed(item) and item["id"] == key), None)
            if same is not None:
                merged[same] = merge_json(merged[same], value)
            elif value not in merged:
                merged.append(value)
        return merged
    return base


DROPPED = object()


def overlay_json(kit, mine, shipped: dict | None = None, path: str = ""):
    if isinstance(kit, dict) and isinstance(mine, dict):
        kept = {key: overlay_json(kit[key], value, shipped, f"{path}/{key}") if key in kit
                else unshipped(value, shipped or {}, f"{path}/{key}") for key, value in mine.items()}
        return {**{key: value for key, value in kept.items() if value is not DROPPED},
                **{key: value for key, value in kit.items() if key not in mine}}
    if shipped is not None and isinstance(kit, list) and isinstance(mine, list):
        retired = shipped.get(path) if isinstance(shipped.get(path), list) else []
        ids = {item["id"] for item in kit if keyed(item)}
        own = [trimmed(item, kit + retired) for item in mine if item not in kit and item not in retired and not (keyed(item) and item["id"] in ids)]
        return kit + [item for item in own if item is not DROPPED]
    return kit


def frame(item) -> dict:
    return {key: value for key, value in item.items() if not isinstance(value, list)}


def trimmed(item, known: list):
    twins = [other for other in known if isinstance(item, dict) and isinstance(other, dict) and frame(other) == frame(item)]
    if not twins:
        return item
    left = {key: [entry for entry in value if not any(entry in twin.get(key, []) for twin in twins)] if isinstance(value, list) else value
            for key, value in item.items()}
    return left if any(isinstance(value, list) and value for value in left.values()) else DROPPED


def unshipped(mine, shipped: dict, path: str):
    if isinstance(mine, dict) and mine:
        kept = {key: rest for key, value in mine.items() if (rest := unshipped(value, shipped, f"{path}/{key}")) is not DROPPED}
        return kept or DROPPED
    if path in shipped and isinstance(mine, list):
        return [item for item in mine if item not in shipped[path]] or DROPPED
    return DROPPED if path in shipped and mine == shipped[path] else mine


def hollow(value) -> bool:
    return isinstance(value, (dict, list)) and all(map(hollow, value.values() if isinstance(value, dict) else value))


def shipped_values(data, path: str = "") -> dict:
    if isinstance(data, dict):
        return {found: items for key, value in data.items() for found, items in shipped_values(value, f"{path}/{key}").items()}
    return {} if data == [] else {path: data}


def keyed(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("id"), str)


def json_indent(data: bytes) -> str:
    return "\t" if data.startswith(b"{\n\t") else "  "


def json_text(data, indent: str = "  ") -> str:
    return json.dumps(data, ensure_ascii=False, indent="\t" if indent == "\t" else 2) + "\n"


def markers(path: str, block: str) -> tuple[str, str]:
    begin, end = BLOCK_MARKERS.get(os.path.splitext(path)[1], HASH_MARKERS)
    if block == PROJECT_BLOCK:
        return begin.replace("harness:begin {id}", "project:begin"), end.replace("harness:end {id}", "project:end")
    return begin.format(id=block), end.format(id=block)


def entry_markers(path: str, entry: dict) -> tuple[str, str]:
    return markers(path, entry.get("block", "core"))


def block_of(text: str, begin: str, end: str) -> tuple[int, int] | None:
    start = text.find(begin)
    stop = text.find(end, start + 1) if start >= 0 else -1
    if start < 0 or stop < 0:
        return None
    return start, stop + len(end)


def block_text(data: bytes, begin: str, end: str) -> bytes | None:
    text = data.decode("utf-8", "replace")
    span = block_of(text, begin, end)
    return None if span is None else text[span[0]:span[1]].encode("utf-8")


class Layout(NamedTuple):
    title: str
    mine: str
    outside: list[str]
    project_first: bool


def layout(path: str, text: str, kit: str) -> Layout:
    lines = text.lstrip("\n").split("\n", 1)
    title = lines[0] if path.endswith(".md") and lines[0].startswith("# ") else ""
    body = (lines[1] if len(lines) > 1 else "") if title else text
    pair = {name: markers(path, name) for name in (kit, PROJECT_BLOCK)}
    spans = {name: block_of(body, *pair[name]) for name in pair}
    mine = ""
    if spans[PROJECT_BLOCK]:
        start, stop = spans[PROJECT_BLOCK]
        mine = body[start + len(pair[PROJECT_BLOCK][0]):stop - len(pair[PROJECT_BLOCK][1])].lstrip("\n").rstrip()
    outside, cursor = [], 0
    for start, stop in sorted(span for span in spans.values() if span):
        outside.append(body[cursor:start])
        cursor = stop
    outside.append(body[cursor:])
    first = bool(spans[PROJECT_BLOCK] and spans[kit] and spans[PROJECT_BLOCK][0] < spans[kit][0])
    return Layout(title, mine, outside, first)


def outside_text(path: str, text: str, kit: str) -> str:
    return "".join(layout(path, text, kit).outside).strip()


def compose(path: str, current: str, template: str, kit: str) -> str:
    block = template[slice(*block_of(template, *markers(path, kit)))]
    found = layout(path, current, kit)
    outside = found.outside
    lines, preamble = outside[0].lstrip("\n").split("\n"), block.split("\n\n", 1)[0].split("\n")[1:]
    if lines[:len(preamble)] == preamble:
        outside[0] = "\n".join(lines[len(preamble):])
    content = "\n\n".join([found.mine] * bool(found.mine) + [part.lstrip("\n").rstrip() for part in outside if part.strip()])
    begin, end = markers(path, PROJECT_BLOCK)
    own = begin + "\n" + (content + "\n" if content else "") + end
    first, second = (own, block) if layout(path, template, kit).project_first else (block, own)
    return (found.title + "\n\n" if found.title else "") + first + "\n\n" + second + "\n"


ENTRY_LINES = {"AGENTS.md": (".harness/kit/AGENTS.md",), "CLAUDE.md": ("@.harness/kit/AGENTS.md", "@.harness/kit/CLAUDE.md")}


def seed_parts(path: str, template: str) -> tuple[str, str, str]:
    found = layout(path, template, "core")
    begin = markers(path, PROJECT_BLOCK)[0]
    preamble = found.outside[0].split(begin, 1)[0].strip() if found.outside else ""
    return found.title, preamble, found.mine


def seed_bytes(path: str, data: bytes) -> bytes:
    template = data.decode("utf-8", "replace")
    return seeded(path, template).encode("utf-8") if markers(path, PROJECT_BLOCK)[0] in template else data


def seeded(path: str, template: str) -> str:
    title, preamble, mine = seed_parts(path, template)
    parts = [part for part in (title, preamble, mine) if part]
    return "\n\n".join(parts) + "\n" if parts else ""


def converted(path: str, current: str, template: str) -> str:
    found = layout(path, current, "core")
    title, preamble, _ = seed_parts(path, template)
    given = {line for line in preamble.split("\n") if line.startswith("@")}
    own = ["\n".join(line for line in part.split("\n") if line not in given).strip()
           for part in [found.mine] + [part.strip() for part in found.outside if part.strip()]]
    parts = [found.title or title, preamble, *[part for part in own if part]]
    return "\n\n".join(part for part in parts if part) + "\n"


def unwired(path: str, text: str) -> list[str]:
    return [line for line in ENTRY_LINES.get(path, ()) if line not in text]
