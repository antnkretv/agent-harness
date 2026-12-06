#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import os
import posixpath
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, msg, kit_record  # noqa: E402
from code_text import FRONTEND_ROOTS, frontend_code, registry_entries  # noqa: E402
from manifest import rule_setting  # noqa: E402
from shell_text import MSG_LINE  # noqa: E402
from text_primitives import is_shell, line_of  # noqa: E402
from text_scan import read, tracked, uses  # noqa: E402

COLUMNS = ("tier", "surface", "level", "expected", "uses", "signals", "key", "where", "template")

LEVELS = ("verbose", "info", "warning", "error")

PART_HELPERS = ("msg_label", "msg_template", "msg", "row", "wait_for", "wait_labeled")
SHELL_FUNCTION = re.compile(r"^([ \t]*)(?:function[ \t]+)?([A-Za-z_][\w-]*)[ \t]*\(\)[ \t]*\{(.*)$")
PY_LEVELS = {"die": "error", "fail": "error", "SystemExit": "error", "error": "error",
             "warn": "warning", "warning": "warning", "debug": "verbose",
             "say": "info", "print": "info", "log": "info"}
PS_LEVELS = (("error", re.compile(r"\bthrow\b|Write-Error|-Failure\b|\bexit\s+[1-9]")),
             ("warning", re.compile(r"Write-Warning")),
             ("verbose", re.compile(r"Write-Verbose|Write-Debug")))

FAILURE = re.compile(r"(?i)не удал|ошибк|отказ|сбой|упал|недоступ|не найден|не задан|не совпада|"
                     r"расход|нарушен|невер|запрещ|прерв|не прош|не ответ|не подтвержд|"
                     r"отклон|предупрежд|не отвеч|таймаут|timeout|failed|error|denied|missing|refused")
SUCCESS = re.compile(r"(?i)^(?!.*\bне\b).*(?:готово|успешно|собран|создан|запущен|начат|"
                     r"заверш|обновлен|применен|поднят|включен|\bok\b|\bdone\b|started|finished)")
PLACEHOLDER = re.compile(r"%s|\{[^{}]*\}|\{\{[^{}]*\}\}")

LOOP_OPEN = re.compile(r"^\s*(?:for|while|until)\b.*\bdo\b|^\s*do\s*$")
LOOP_CLOSE = re.compile(r"(?:^|[;\s])done\b")
UI_LITERAL = re.compile(r"""['"`]([A-Za-z0-9_.:-]+)['"`]""")
UI_PREFIX = re.compile(r"""[`'"]([A-Za-z0-9_.-]+)\.(?:\$\{|['"`]\s*\+)""")
UI_SOURCES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".astro", ".vue", ".html")
PLURAL = re.compile(r"_(?:zero|one|two|few|many|other)$")


@dataclass
class Message:
    surface: str
    registry: str
    line: int
    key: str
    template: str
    level: str = ""
    sites: list[tuple[str, int, str, set[str]]] = field(default_factory=list)
    hits: int = 0
    around: set[str] = field(default_factory=set)
    signals: set[str] = field(default_factory=set)
    expected: str = ""
    tier: str = ""


def shell_helpers(files: dict[str, str]) -> dict[str, str]:
    bodies: dict[str, list[str]] = defaultdict(list)
    for path, text in files.items():
        if not is_shell(path, text):
            continue
        lines = text.split("\n")
        for index, line in enumerate(lines):
            m = SHELL_FUNCTION.match(line)
            if not m:
                continue
            indent, name, rest = m.groups()
            body = [rest]
            if not rest.rstrip().endswith("}"):
                for tail in lines[index + 1:]:
                    if tail.rstrip() == indent + "}":
                        break
                    body.append(tail)
            bodies[name].append("\n".join(body))

    def own(body: str) -> str:
        if re.search(r"\b(?:VERBOSE|DEBUG)\b", body):
            return "verbose"
        if re.search(r"\bexit\s+(?:[1-9]|\"?\$)", body):
            return "error"
        if ">&2" in body:
            return "warning"
        return "info" if re.search(r"\b(?:printf|echo)\b", body) else ""

    levels = {name: max((own(b) for b in found), key=lambda x: LEVELS.index(x) if x else -1)
              for name, found in bodies.items()}
    for _ in range(3):
        for name, found in bodies.items():
            if levels[name] == "verbose":
                continue
            called = {levels.get(word, "") for body in found for word in re.findall(r"[A-Za-z_][\w-]*", body)
                      if word != name}
            best = max(called | {levels[name]}, key=lambda x: LEVELS.index(x) if x else -1)
            levels[name] = best
    return {name: level for name, level in levels.items() if level}


def shell_level(line: str, column: int, helpers: dict[str, str]) -> str:
    before = line[:column]
    for word in reversed(re.findall(r"[A-Za-z_][\w-]*", before)):
        if word in PART_HELPERS:
            return "part" if word != "msg" or "$(msg" in before[-8:] else "info"
        if word in helpers:
            return helpers[word]
    return "info"


def shell_loops(text: str) -> set[int]:
    inside, depth = set(), 0
    for number, line in enumerate(text.split("\n"), 1):
        code = line.split("#", 1)[0]
        if LOOP_OPEN.search(code):
            depth += 1
        if depth:
            inside.add(number)
        if LOOP_CLOSE.search(code) and depth:
            depth -= 1
    return inside


def python_sites(text: str) -> list[tuple[str, int, str, set[str]]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = getattr(node.func, "id", getattr(node.func, "attr", ""))
        args = [arg.value if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else None
                for arg in node.args[:2]]
        if name == "annotation" and len(args) == 2 and args[1]:
            key, level = args[1], args[0] if args[0] in ("error", "warning") else "info"
        elif name in ("die", "fail", "warn", "say", "msg") and args[0]:
            key, level = args[0], PY_LEVELS.get(name, "")
        else:
            continue
        context, current = set(), node
        while current in parents:
            current = parents[current]
            if isinstance(current, (ast.For, ast.While, ast.comprehension)):
                context.add("loop")
            elif isinstance(current, ast.ExceptHandler):
                context.add("handler")
            elif isinstance(current, ast.Raise) and not level:
                level = "error"
            elif isinstance(current, ast.Call) and not level:
                stderr = any(kw.arg == "file" and "stderr" in ast.unparse(kw.value) for kw in current.keywords)
                level = "warning" if stderr else PY_LEVELS.get(
                    getattr(current.func, "id", getattr(current.func, "attr", "")), "")
        found.append((key, node.lineno, level or "part", context))
    return found


def script_sites(path: str, text: str, helpers: dict[str, str]) -> list[tuple[str, int, str, set[str]]]:
    if path.endswith(".py"):
        return python_sites(text)
    found = uses(path, text)
    if not found:
        return []
    lines = text.split("\n")
    loops = shell_loops(text) if not path.endswith(".ps1") else set()
    sites = []
    for key, number in found:
        line = lines[number - 1] if number <= len(lines) else ""
        column = max(line.find("@" + key), line.find(key))
        if path.endswith(".ps1"):
            level = next((name for name, pattern in PS_LEVELS if pattern.search(line[:column])), "info")
        else:
            level = shell_level(line, column, helpers)
        sites.append((key, number, level, {"loop"} if number in loops else set()))
    return sites


def script_inventory(files: dict[str, str], registries: list[str]) -> list[Message]:
    messages = {}
    for path in registries:
        text = files[path]
        for m in MSG_LINE.finditer(text):
            messages[m.group(1)] = Message("script", path, line_of(text, m.start()), m.group(1), m.group(2))
    helpers = shell_helpers(files)
    for path, text in files.items():
        if path.endswith("messages.env"):
            continue
        for key, number, level, context in script_sites(path, text, helpers):
            if key in messages:
                messages[key].sites.append((path, number, level, context))
    for message in messages.values():
        levels = {site[2] for site in message.sites}
        standalone = [level for level in levels if level != "part"]
        message.level = max(standalone, key=LEVELS.index) if standalone else ("part" if levels else "")
    return list(messages.values())


def ui_inventory(files: dict[str, str], registries: list[str]) -> list[Message]:
    roots = re.compile(rf"^(?:{FRONTEND_ROOTS})")

    def root_of(path: str) -> str:
        match = roots.match(path)
        return match.group(0) if match else ""

    owners = {root_of(path) for path in registries} - {""}
    sources: dict[str, list[str]] = defaultdict(list)
    for p, body in files.items():
        if p.endswith(UI_SOURCES):
            root = root_of(p)
            sources[root if root in owners else ""].append(frontend_code(p, body))
    shared = Counter(UI_LITERAL.findall("\n".join(sources[""])))
    shared_prefixes = set(UI_PREFIX.findall("\n".join(sources[""])))
    scanned: dict[str, tuple[Counter, set[str]]] = {}
    found = []
    for path in registries:
        text = files[path]
        app = root_of(path) or posixpath.dirname(path) + "/"
        if app not in scanned:
            code = "\n".join(sources.get(app, []))
            scanned[app] = (Counter(UI_LITERAL.findall(code)) + shared, set(UI_PREFIX.findall(code)) | shared_prefixes)
        literals, built = scanned[app]
        prefixes = {literal.rstrip(".") for literal in literals} | built
        try:
            entries = list(registry_entries(path, text))
        except ValueError:
            continue
        for key, value, offset in entries:
            message = Message("ui", path, line_of(text, offset), key, value, "user")
            message.hits = literals[key] + literals[PLURAL.sub("", key)] + literals[key.split(".", 1)[-1]]
            parts = key.split(".")
            if not message.hits and any(".".join(parts[:n]) in prefixes for n in range(1, len(parts))):
                message.signals.add("dynamic")
            found.append(message)
    return found


def predict(message: Message) -> None:
    template, around = message.template, message.around
    failure, success = bool(FAILURE.search(template)), bool(SUCCESS.search(template))
    if message.level == "user":
        message.expected = "user"
    elif "handler" in around or failure:
        message.expected = "error" if message.level == "error" else "warning"
    elif success:
        message.expected = "info"
    else:
        message.expected = message.level
    if not (message.sites or message.hits) and "dynamic" not in message.signals:
        message.signals.add("unused")
    if message.level == "verbose":
        message.signals.add("verbose")
    if "loop" in around and message.level in ("info", "verbose"):
        message.signals.add("loop")
    if message.level in ("info", "verbose") and message.expected in ("warning", "error"):
        message.signals.add("level-low")
    if message.level == "warning" and success and not failure and "handler" not in around:
        message.signals.add("level-high")
    if message.level == "info" and not PLACEHOLDER.search(template):
        message.signals.add("no-data")


def classify(message: Message) -> None:
    signals = message.signals
    if message.level in ("user", "part"):
        message.tier = "-" if message.level == "part" else "U"
        if signals & {"unused", "duplicate"}:
            message.tier += "!"
    elif signals & {"unused", "verbose", "duplicate"}:
        message.tier = "C"
    elif message.level in ("warning", "error") or "handler" in message.around:
        message.tier = "A"
    else:
        message.tier = "B"


def mark_duplicates(messages: list[Message]) -> None:
    groups = defaultdict(list)
    for message in messages:
        if message.surface == "ui":
            continue
        normal = PLACEHOLDER.sub("%", message.template).strip().rstrip(".").lower()
        if len(normal) > 3:
            groups[(message.registry, normal)].append(message)
    for group in groups.values():
        for message in group[1:]:
            message.signals.add("duplicate")


def inventory(prefixes: list[str]) -> list[Message]:
    files = {path: read(path) for path in tracked() if not kit_record(path)}
    files = {path: text for path, text in files.items() if text}
    dictionaries = set(rule_setting("prose", "localeDictionaries"))

    def registries(test) -> list[str]:
        return [path for path in files if test(path) and (not prefixes or path.startswith(tuple(prefixes)))]

    messages = [
        *script_inventory(files, registries(lambda p: p.endswith("messages.env") or (
            is_shell(p, files[p]) and MSG_LINE.search(files[p])))),
        *ui_inventory(files, registries(lambda p: posixpath.basename(p) in dictionaries)),
    ]
    mark_duplicates(messages)
    for message in messages:
        message.around = set().union(*(site[3] for site in message.sites))
        predict(message)
        classify(message)
    return messages


def row(message: Message) -> list[str]:
    where = f"{message.registry}:{message.line}"
    if message.sites:
        where += f" <- {message.sites[0][0]}:{message.sites[0][1]}"
    return [message.tier, message.surface, message.level, message.expected, str(len(message.sites) or message.hits),
            ",".join(sorted(message.signals)), message.key, where, " ".join(message.template.split())]


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("inventory_cli"))
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    messages = inventory([p.rstrip("/") + ("/" if os.path.isdir(os.path.join(ROOT, p)) else "")
                          for p in args.path])
    if args.summary:
        tiers = Counter(m.tier for m in messages)
        signals = Counter(s for m in messages for s in m.signals)
        print(msg("inventory_summary", len(messages), ", ".join(f"{k} {v}" for k, v in sorted(tiers.items())),
                  ", ".join(f"{k} {v}" for k, v in signals.most_common()) or "-"))
        return 0
    print("\t".join(COLUMNS))
    for message in sorted(messages, key=lambda m: (m.tier, m.registry, m.line)):
        print("\t".join(row(message)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
