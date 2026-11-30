#!/usr/bin/env python3
"""Перенос правил и скиллов агентов в .agents и сборка правила-указателя в один файл с текстом.

    ./.harness/hooks/python.cmd .harness/scripts/agent/agent-rules.py --dry-run   # план без записи
    ./.harness/hooks/python.cmd .harness/scripts/agent/agent-rules.py

Свое правило проекта из .claude/rules и .cursor/rules, в том числе из подкаталогов и в формате .mdc, ложится
в корень .agents/rules файлом .md под уникальным именем с фронтматтером обоих агентов; свой скилл из
.claude/skills, .cursor/skills и .codex/skills - в .agents/skills, копия скилла установки harness-*
удаляется. Правило-указатель проекта, чей текст лежит в одном документе или скилле проекта, получает этот
текст, а документ удаляется. Ссылки внутри перенесенных файлов и ссылки на них из Markdown проекта
пересчитываются. Файлы комплекта по lock.json скрипт не трогает: их ставит apply.

Коды возврата: 0 - перенесено или переносить нечего, 1 - конфликт имен или указатель, который скрипт не
собирает: вывод называет файл, а дерево не меняется.
"""
from __future__ import annotations

import argparse
import os
import posixpath
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import quote, unquote

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
import agent_links  # noqa: E402
from ci_common import CODE_SPAN, ROOT, kit_owned, listed, msg  # noqa: E402

ADAPTER_RULES = (".claude/rules", ".cursor/rules")
ADAPTER_SKILLS = (".claude/skills", ".cursor/skills", ".codex/skills")
RULE_SUFFIXES = (".md", ".mdc")
ROOT_INSTRUCTIONS = ("README.md", "AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "REVIEW.md")
POINTER_WORDS = 40
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
LINK = re.compile(r"(\[[^\]]*\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")
FENCE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.S | re.M)
EXTERNAL = re.compile(r"^(https?:|mailto:|#|[a-z][a-z0-9+.-]*:)", re.I)
WORD = re.compile(r"\w+")
HEADING_LINE = re.compile(r"^#.*$", re.M)
H1 = re.compile(r"^# (.+)$", re.M)


def read(path: str) -> str:
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


def linked(path: str) -> bool:
    return os.path.islink(os.path.join(ROOT, path))


def own_tree(directory: str) -> list[str]:
    root = os.path.join(ROOT, directory)
    if linked(directory) or not os.path.isdir(root):
        return []
    found = []
    for current, folders, names in os.walk(root):
        folders[:] = sorted(name for name in folders if not os.path.islink(os.path.join(current, name)))
        place = os.path.relpath(current, ROOT).replace(os.sep, "/")
        found += [f"{place}/{name}" for name in sorted(names) if not os.path.islink(os.path.join(current, name))]
    return found


def front_matter(text: str) -> tuple[dict[str, object], list[str], str]:
    block = FRONT_MATTER.match(text)
    if not block:
        return {}, [], text
    keys: dict[str, object] = {}
    order: list[str] = []
    key = ""
    for line in block.group(1).splitlines():
        item = re.match(r"^\s*-\s+(.*)$", line)
        if item and key:
            value = keys.get(key)
            keys[key] = [*(value if isinstance(value, list) else []), unquoted(item.group(1))]
            continue
        name, separator, value = line.partition(":")
        if separator and not line[:1].isspace():
            key = name.strip()
            order.append(key)
            keys[key] = unquoted(value.strip()) if value.strip() else []
    return keys, order, text[block.end():]


def unquoted(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def patterns(value: object) -> list[str]:
    items = value if isinstance(value, list) else [value] if value else []
    found = []
    for item in items:
        found += split_globs(str(item))
    return found


def split_globs(value: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in value:
        depth += (char == "{") - (char == "}")
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [unquoted(part) for part in parts if part.strip()]


def rule_text(keys: dict[str, object], order: list[str], body: str, fallback: str) -> str:
    matchers = list(dict.fromkeys(patterns(keys.get("globs")) + patterns(keys.get("paths")))) or ["**/*"]
    always = str(keys.get("alwaysApply", "false")).lower() == "true"
    description = str(keys.get("description") or "").strip() or fallback
    lines = ["---", f"description: {description}", f"globs: \"{','.join(matchers)}\"",
             f"alwaysApply: {'true' if always else 'false'}", "paths:"]
    lines += [f"  - \"{pattern}\"" for pattern in matchers]
    for key in order:
        if key in ("description", "globs", "alwaysApply", "paths"):
            continue
        value = keys[key]
        lines += [f"{key}:", *(f"  - {item}" for item in value)] if isinstance(value, list) else [f"{key}: {value}"]
    return "\n".join(lines) + "\n---\n\n" + body.lstrip("\n")


def heading(body: str, fallback: str) -> str:
    found = H1.search(body)
    return found.group(1).strip() if found else fallback


class Plan:
    def __init__(self, files: list[str], owned: set[str]) -> None:
        self.files = files
        self.owned = owned
        self.moves: dict[str, str] = {}
        self.folders: dict[str, str] = {}
        self.merged: dict[str, str] = {}
        self.removed: list[str] = []
        self.problems: list[str] = []
        rules = os.path.join(ROOT, agent_links.RULES)
        self.taken = {name for name in (os.listdir(rules) if os.path.isdir(rules) else []) if name.endswith(".md")}

    def place_rule(self, path: str) -> None:
        folder, name = posixpath.split(path)
        stem = posixpath.splitext(name)[0]
        parent = posixpath.basename(folder)
        for candidate in (f"{stem}.md", f"{parent}-{stem}.md"):
            if candidate not in self.taken:
                self.taken.add(candidate)
                self.moves[path] = f"{agent_links.RULES}/{candidate}"
                return
        self.problems.append(msg("agent_rules_name_taken", path, agent_links.RULES, stem))

    def rules(self) -> None:
        for directory in ADAPTER_RULES:
            for path in own_tree(directory):
                link = posixpath.dirname(path) == directory and posixpath.basename(path).startswith(agent_links.PREFIX)
                if path.endswith(RULE_SUFFIXES) and not link:
                    self.place_rule(path)
        for path in own_tree(agent_links.RULES):
            nested = posixpath.dirname(path) != agent_links.RULES
            if path.endswith(RULE_SUFFIXES) and (nested or path.endswith(".mdc")) and path not in self.owned:
                if not nested:
                    self.taken.discard(posixpath.basename(path))
                self.place_rule(path)

    def skills(self) -> None:
        for directory in ADAPTER_SKILLS:
            root = os.path.join(ROOT, directory)
            if linked(directory) or not os.path.isdir(root):
                continue
            for name in sorted(os.listdir(root)):
                source = f"{directory}/{name}"
                if not os.path.isdir(os.path.join(ROOT, source)) or linked(source):
                    continue
                if name.startswith(agent_links.PREFIX):
                    self.removed.append(source)
                    continue
                target = f"{agent_links.SKILLS}/{name}"
                if os.path.exists(os.path.join(ROOT, target)) or target in self.folders.values():
                    self.problems.append(msg("agent_rules_skill_taken", source, target))
                    continue
                self.folders[source] = target
                for path in own_tree(source):
                    self.moves[path] = target + path[len(source):]

    def final_rules(self) -> dict[str, str]:
        rules = {path: path for path in self.files if posixpath.dirname(path) == agent_links.RULES
                 and path.endswith(".md") and path not in self.owned and path not in self.moves}
        rules.update({new: old for old, new in self.moves.items() if posixpath.dirname(new) == agent_links.RULES})
        return rules

    def pointers(self) -> None:
        claimed: dict[str, str] = {}
        for rule, origin in sorted(self.final_rules().items()):
            sources = pointer_sources(read(origin), posixpath.dirname(origin))
            if sources is None:
                continue
            documents = [source for source in sources if os.path.isfile(os.path.join(ROOT, source))]
            document = documents[0] if len(documents) == 1 and len(sources) == 1 else ""
            if not document or not self.mergeable(document) or document in claimed:
                self.problems.append(msg("agent_rules_pointer_manual", origin, ", ".join(sources) or "-"))
                continue
            claimed[document] = rule
            self.merged[rule] = document
            self.moves.setdefault(document, rule)
            if posixpath.basename(document) == "SKILL.md":
                self.folders[posixpath.dirname(document)] = rule

    def mergeable(self, document: str) -> bool:
        if not document.endswith(".md") or document in self.owned or posixpath.dirname(document) == agent_links.RULES:
            return False
        if "/" not in document and document in ROOT_INSTRUCTIONS:
            return False
        if posixpath.basename(document) == "SKILL.md":
            return own_tree(posixpath.dirname(document)) == [document]
        return True

    def moved(self, path: str) -> str:
        if path in self.moves:
            return self.moves[path]
        for old, new in self.folders.items():
            if path == old:
                return new
            if path.startswith(old + "/") and not new.endswith(".md"):
                return new + path[len(old):]
        return path


def pointer_sources(text: str, folder: str) -> list[str] | None:
    _, _, body = front_matter(text)
    plain = FENCE.sub("", body)
    own = WORD.findall(LINK.sub("", CODE_SPAN.sub("", HEADING_LINE.sub("", plain))))
    if len(own) >= POINTER_WORDS:
        return None
    found = []
    for _, target, _ in LINK.findall(CODE_SPAN.sub("", plain)):
        target = unquote(target)
        if EXTERNAL.match(target) or not target.partition("#")[0]:
            continue
        found.append(resolve(folder, target.partition("#")[0]))
    return sorted({path for path in found if path.endswith(".md") and posixpath.dirname(path) != agent_links.RULES}) or None


def resolve(folder: str, target: str) -> str:
    return posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target))


def rewrite_links(text: str, origin: str, final: str, plan: Plan) -> str:
    origin_dir, final_dir = posixpath.dirname(origin), posixpath.dirname(final)

    def replace(found: re.Match) -> str:
        opening, target, closing = found.groups()
        if EXTERNAL.match(target):
            return found.group(0)
        path, separator, anchor = target.partition("#")
        if not path:
            return found.group(0)
        resolved = resolve(origin_dir, unquote(path))
        moved = plan.moved(resolved)
        if moved == resolved and origin_dir == final_dir:
            return found.group(0)
        if moved == final and anchor:
            return f"{opening}#{anchor}{closing}"
        if path.startswith("/"):
            written = "/" + moved
        else:
            written = posixpath.relpath(moved, final_dir or ".")
        if path.endswith("/") and not written.endswith("/"):
            written += "/"
        if path != unquote(path) or " " in written:
            written = quote(written, safe="/")
        return f"{opening}{written}{separator}{anchor}{closing}"

    return outside_code(text, lambda part: LINK.sub(replace, part))


def outside_code(text: str, change) -> str:
    pieces, last = [], 0
    for code in re.finditer(FENCE.pattern + "|" + CODE_SPAN.pattern, text, FENCE.flags):
        pieces += [change(text[last:code.start()]), code.group(0)]
        last = code.end()
    pieces.append(change(text[last:]))
    return "".join(pieces)


def compose(plan: Plan) -> dict[str, str]:
    written: dict[str, str] = {}
    for path in sorted(set(plan.files) | set(plan.moves)):
        if not path.endswith((".md", ".mdc")) or path in plan.owned or path in plan.merged.values():
            continue
        final = plan.moved(path)
        if not os.path.isfile(os.path.join(ROOT, path)):
            continue
        text = rewrite_links(read(path), path, final, plan)
        if final in plan.merged or (posixpath.dirname(final) == agent_links.RULES and path != final):
            keys, order, body = front_matter(text)
            fallback = posixpath.splitext(posixpath.basename(final))[0]
            if final in plan.merged:
                document = plan.merged[final]
                _, _, body = front_matter(read(document))
                body = rewrite_links(body, document, final, plan)
            keys.setdefault("description", heading(body, fallback))
            text = rule_text(keys, order, body, fallback)
        if text != read(path) or final != path:
            written[final] = text
    return written


def apply(plan: Plan, written: dict[str, str]) -> None:
    for old, new in plan.moves.items():
        if new not in written and old not in plan.merged.values():
            os.makedirs(os.path.dirname(os.path.join(ROOT, new)), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, old), os.path.join(ROOT, new))
    for path, text in written.items():
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    gone = [old for old, new in plan.moves.items() if old != new] + plan.removed
    for path in gone:
        target = os.path.join(ROOT, path)
        if os.path.isdir(target) and not os.path.islink(target):
            shutil.rmtree(target)
        elif os.path.lexists(target):
            os.remove(target)
        folder = os.path.dirname(target)
        while folder != ROOT and os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
            folder = os.path.dirname(folder)
    try:
        agent_links.ensure(Path(ROOT))
    except OSError as error:
        print(msg("agent_links_failed", error), file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="напечатать план и ничего не писать")
    args = parser.parse_args()
    files = listed()
    plan = Plan(files, kit_owned())
    plan.rules()
    plan.skills()
    plan.pointers()
    for problem in plan.problems:
        print(problem, file=sys.stderr)
    if plan.problems:
        print(msg("agent_rules_stopped", len(plan.problems)), file=sys.stderr)
        return 1
    written = compose(plan)
    for old, new in sorted(plan.moves.items()):
        if old not in plan.merged.values():
            print(msg("agent_rules_moved", old, new))
    for rule, document in sorted(plan.merged.items()):
        print(msg("agent_rules_merged", document, rule))
    for path in plan.removed:
        print(msg("agent_rules_removed", path))
    changed = sorted(path for path in written if path not in plan.moves.values())
    for path in changed:
        print(msg("agent_rules_links", path))
    if not (plan.moves or plan.removed or changed):
        print(msg("agent_rules_nothing"))
        return 0
    if args.dry_run:
        print(msg("agent_rules_dry_run"))
        return 0
    apply(plan, written)
    print(msg("agent_rules_done"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
