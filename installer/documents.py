from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import NamedTuple

from .links import LINK, target_of
from .resources import BLOCK_MARKERS, HASH_MARKERS, PROJECT_BLOCK, sha256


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


def scalar_list(value) -> bool:
    return isinstance(value, list) and not any(isinstance(item, (dict, list)) for item in value)


def overlay_json(kit, mine, shipped: dict | None = None, path: str = ""):
    if isinstance(kit, dict) and isinstance(mine, dict):
        return {**{key: overlay_json(kit[key], value, shipped, f"{path}/{key}") if key in kit else value
                   for key, value in mine.items()},
                **{key: value for key, value in kit.items() if key not in mine}}
    if shipped is not None and scalar_list(kit) and scalar_list(mine):
        retired = shipped.get(path, [])
        return kit + [item for item in mine if item not in kit and item not in retired]
    return kit


def kit_lists(data, path: str = "") -> dict[str, list]:
    if isinstance(data, dict):
        return {found: items for key, value in data.items() for found, items in kit_lists(value, f"{path}/{key}").items()}
    return {path: data} if scalar_list(data) and data else {}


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
    head: str
    mine: str
    outside: list[str]
    tail: str
    project_first: bool


def project_wrapper(path: str, text: str) -> tuple[str, str, str]:
    if not path.endswith((".props", ".targets")):
        return "", text, ""
    text = re.sub(r"<Project\b([^>]*?)\s*/>", r"<Project\1>\n</Project>", text, count=1)
    opening, closing = re.search(r"<Project\b[^>]*>", text), text.rfind("</Project>")
    if opening is None or closing < opening.end():
        return "", text, ""
    return text[:opening.end()], text[opening.end():closing], text[closing:]


def layout(path: str, text: str, kit: str) -> Layout:
    lines = text.lstrip("\n").split("\n", 1)
    title = lines[0] if path.endswith(".md") and lines[0].startswith("# ") else ""
    head, body, tail = project_wrapper(path, (lines[1] if len(lines) > 1 else "") if title else text)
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
    return Layout(title, head, mine, outside, tail, first)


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
    own = begin + "\n" + (content + "\n" if content else "") + ("  " if found.head else "") + end
    first, second = (own, block) if layout(path, template, kit).project_first else (block, own)
    if found.head or found.tail:
        return found.head + "\n  " + first + "\n  " + second + "\n" + found.tail
    return (found.title + "\n\n" if found.title else "") + first + "\n\n" + second + "\n"


ENTRY_LINES = {"AGENTS.md": (".harness/AGENTS.md",), "CLAUDE.md": ("@.harness/AGENTS.md", "@.harness/CLAUDE.md")}


LEGACY_PREAMBLES = {"AGENTS.md": (
    "Общие правила агентов и конвейера приходят с комплектом harness: до работы прочитай целиком "
    "`.harness/AGENTS.md`, его ставит `python3 .harness/ah.py install`. Вход в конвейер - "
    "[`.harness/README.md`](.harness/README.md). Ниже - правила этого проекта.",
), "docs/README.md": (
    "Документы методологии harness - конвейеры, SDD, шаблоны, промпты, окружение и параметры - перечисляет "
    "`.harness/docs/README.md`, их ставит `python3 .harness/ah.py install`. Ниже - документы проекта.",
), "docs/platform/adr/README.md": (
    "Нумерация, порог, заведение и жизненный цикл решения - `.harness/docs/adr.md`, его ставит "
    "`python3 .harness/ah.py install`. Ниже - решения проекта.",
), ".agents/skills/README.md": (
    "Скиллы комплекта harness перечисляет `.harness/docs/skills.md`, их ставит "
    "`python3 .harness/ah.py install`. Здесь - скиллы проекта. ## Проектные скиллы",
)}


LEGACY_PROXIES = {
    "CONTRIBUTING.md": ("# Contributing", "Общие правила коммитов, веток, PR, задач и релиза - `.harness/CONTRIBUTING.md`, "
                        "его ставит `python3 .harness/ah.py install`. Ниже - правила этого проекта."),
    "REVIEW.md": ("# Review", "Стандарт ревью и веса находок - `.harness/REVIEW.md`, его ставит "
                  "`python3 .harness/ah.py install`. Ниже - правила ревью этого проекта."),
}
PROJECT_MARKER_LINE = re.compile(r"^<!-- project:(?:begin|end) -->[ \t]*(?:\r?\n|$)", re.M)


def unproxied(path: str, data: bytes) -> bytes | None:
    title, legacy = LEGACY_PROXIES[path]
    text = data.decode("utf-8", "surrogateescape")
    found = re.search(r"\s+".join(re.escape(word) for word in legacy.split()) + r"\s*", text)
    if found is None:
        return None
    rest = PROJECT_MARKER_LINE.sub("", text[:found.start()] + text[found.end():])
    return b"" if rest.strip() in ("", title) else rest.encode("utf-8", "surrogateescape")


def refreshed(path: str, text: str, template: str) -> str | None:
    preamble = seed_parts(path, template)[1]
    for legacy in LEGACY_PREAMBLES.get(path, ()):
        pattern = r"\s+".join(re.escape(word) for word in legacy.split())
        found = re.search(pattern, text)
        if found and preamble:
            return text[:found.start()] + preamble + text[found.end():]
    return None


def seed_parts(path: str, template: str) -> tuple[str, str, str]:
    found = layout(path, template, "core")
    begin = markers(path, PROJECT_BLOCK)[0]
    preamble = found.outside[0].split(begin, 1)[0].strip() if found.outside else ""
    return found.title, preamble, found.mine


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


RETIRED_SEEDS = {
    "docs/platform/architecture/gates.md": (
        "04ac5920ffe900cc8e5c3ad6387d7ffffd9ecc491319a949bff0ddd4df11c885",
        "40ca68dc36a26aed9fd05ccaf0459572656307056d6085a3c5dca7e86166eeed",
        "42d001a7380233adc3f88d30c31e353808d6529e7df8f2359b4c56c3d706685c",
        "6d178634a672347ab59103f1e0cdf8bd95edaff75a2b2336e73a902ffe42f297",
        "9f4c762608fed8a2514fea1e1e5bdee507653af16594f6ed2887943d8916aedc",
        "be15a420513d19ecbbd4a54a0aa821462d6b460175999e1368fb2ea1f217e0db",
        "d7a8c9b55386990ffc6e2422695ae602c1f1e0abb8cbb14c0d5304b34644b894",
        "e81671d418b8e904bd3cfb9884d502425a867b6495f4e29f94be87a771b96327",
    ),
    "docs/platform/architecture/area-map.md": (
        "4c9e70ab16aad2b416f625d13eeb3ef35294524b2476cfe169d896e71e337a67",
        "8e4d31ec78f22bcdc58ca769d75364b8e1ff32c547ffe0274491678ec2a53b04",
        "b748c24b786cf88211cd838f7b126b0f02a83082c5f31e40bd96ddf3ab39668b",
    ),
    "docs/platform/delivery/deploy.md": (
        "5c5bede94d6b8681286a0f480805a25b412c132b408f605a03fb30b647e859ef",
        "b0ac1ef709197059e8766e07808f7eee6b299549206923cc54b02e1ef82ec0ea",
    ),
    "docs/platform/operations/dashboards.md": (
        "2ff9006a8e9b28611019544cece196d8302b6f1fdbb187bc9e59fb0d2462d6e8",
        "8aabbb0e8343f3015f8a5f639d5a60b4ce9de511600e9854abb347a707d64685",
    ),
    "docs/platform/operations/local-stack.md": (
        "62db5241ba00fc460190acf953a093d4960df57bca7402ac5a89fcceaddd3c29",
        "9af363186fb50c2f12f16d9399f4995f47763ca2b0cf582b4a428ea17f2763e0",
    ),
}


LEGACY_LINES = {
    ".agents/rules/documentation.md": (
        ("| [`architecture/gates.md`](../../docs/platform/architecture/gates.md) | архитектурные гейты |", ""),
        ("| [`architecture/area-map.md`](../../docs/platform/architecture/area-map.md) | карта областей |", ""),
    ),
    ".agents/rules/test-usefulness.md": (
        ("([gates.md](../../docs/platform/architecture/gates.md)), а не бюджет теста.", "(`.harness/docs/gates.md`), а не бюджет теста."),
        ("| Архитектурные гейты по стекам | [gates.md](../../docs/platform/architecture/gates.md) |",
         "| Архитектурные гейты по стекам | `.harness/docs/gates.md` |"),
    ),
    ".agents/rules/text.md": (
        ("задают [реестры текста](../../docs/platform/architecture/gates.md#реестры-текста).",
         "задают реестры текста (`.harness/docs/gates.md#реестры-текста`)."),
    ),
    ".specify/memory/constitution.md": (
        ("- архитектурный контроль и гейт у конвенции - [gates.md](../../docs/platform/architecture/gates.md);",
         "- архитектурный контроль и гейт у конвенции - `.harness/docs/gates.md`;"),
    ),
    "docs/README.md": (
        ("| [архитектурные гейты](platform/architecture/gates.md) | границы слоев и проверки по стекам |", ""),
        ("| [карта областей](platform/architecture/area-map.md) | сопоставление пути с областью и потребители общего слоя |", ""),
        ("| [выкладка](platform/delivery/deploy.md) | контракт сборки и выкладки проекта |", ""),
        ("| [дашборды](platform/operations/dashboards.md) | панели и источники данных проекта |", ""),
        ("| [локальный стек](platform/operations/local-stack.md) | подготовка, запуск и проверка окружения проекта |", ""),
    ),
}


def untouched(path: str, data: bytes) -> bool:
    return sha256(data.replace(b"\r\n", b"\n")) in RETIRED_SEEDS[path]


def relinked(path: str, text: str, present: Callable[[str], bool]) -> str:
    for old, new in LEGACY_LINES.get(path, ()):
        if any(target in RETIRED_SEEDS and present(target)
               for target in (target_of(path, found.group(2)) for found in LINK.finditer(old))):
            continue
        words = r"\s+".join(re.escape(word) for word in old.split())
        if new:
            text = re.sub(words, lambda _: new, text)
        else:
            text = re.sub(r"^[ \t]*" + words + r"[ \t]*(?:\r?\n|\Z)", "", text, flags=re.M)
    return text


def unwired(path: str, text: str) -> list[str]:
    return [line for line in ENTRY_LINES.get(path, ()) if line not in text]
