#!/usr/bin/env python3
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
from path_glob import glob_matches  # noqa: E402
import manifest  # noqa: E402
if "--root" in sys.argv[:-1]:
    manifest.set_root(sys.argv[sys.argv.index("--root") + 1])
from ci_common import CODE_SPAN, ROOT, kit_owned, kit_record, listed, msg, template_content  # noqa: E402
from git_command import git_run  # noqa: E402

ADAPTER_RULES = tuple(f"{folder}/rules" for folder in sorted(agent_links.agent_folders(Path(ROOT))))
ADAPTER_SKILLS = tuple(f"{folder}/skills" for folder in sorted(agent_links.agent_folders(Path(ROOT))))
FOLDER_SUFFIX = {f"{folder}/rules": suffix for folder, suffix, _ in agent_links.ADAPTERS}
PLAIN_RULES = tuple(f"{folder}/" for folder, suffix, _ in agent_links.ADAPTERS if suffix == ".md")
KIT_RULE = "ah-"
AGENT_SUFFIX = re.compile(r"(?:" + "|".join(map(re.escape, agent_links.AGENT_SUFFIXES)) + r")\b" if agent_links.AGENT_SUFFIXES else r"(?!)")
AGENT_FORMAT = re.compile(r"(?<![\w./-])" + AGENT_SUFFIX.pattern)
MANIFEST = ".harness/project/manifest.json"
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
LINK = re.compile(r"(\[[^\]]*\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")
FENCE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.S | re.M)
EXTERNAL = re.compile(r"^(https?:|mailto:|#|[a-z][a-z0-9+.-]*:)", re.I)
H1 = re.compile(r"^# (.+)$", re.M)


def linked(path: str) -> bool:
    return agent_links.linked(os.path.join(ROOT, path))


def own_tree(directory: str) -> list[str]:
    root = os.path.join(ROOT, directory)
    if linked(directory) or not os.path.isdir(root):
        return []
    found = []
    for current, folders, names in os.walk(root):
        folders[:] = sorted(name for name in folders if not agent_links.linked(os.path.join(current, name)))
        place = os.path.relpath(current, ROOT).replace(os.sep, "/")
        found += [f"{place}/{name}" for name in sorted(names) if not agent_links.linked(os.path.join(current, name))]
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


def chunks(text: str) -> dict[str, list[str]]:
    block = FRONT_MATTER.match(text)
    found: dict[str, list[str]] = {}
    key = ""
    for line in block.group(1).splitlines() if block else []:
        name, separator, _ = line.partition(":")
        if separator and line[:1] not in (" ", "\t", "#", "-"):
            key = name.strip()
        found.setdefault(key, []).append(line)
    return found


def scalar(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def unquoted(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value


def patterns(value: object) -> list[str]:
    items = value if isinstance(value, list) else [value] if value else []
    found = []
    for item in items:
        item = str(item).strip()
        found += split_globs(item[1:-1] if item.startswith("[") and item.endswith("]") else item)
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


def always(keys: dict[str, object]) -> bool:
    return str(keys.get("alwaysApply", "false")).lower() == "true"


def matchers_of(keys: dict[str, object]) -> list[str]:
    return list(dict.fromkeys(patterns(keys.get("globs")) + patterns(keys.get("paths"))))


def rule_text(keys: dict[str, object], raw: dict[str, list[str]], body: str, fallback: str) -> str:
    matchers = matchers_of(keys) or (["**/*"] if always(keys) else [])
    described = keys.get("description") or ""
    description = raw.get("description") if "description" in raw and str(described).strip() else \
        [f"description: {scalar(str(described).strip() or fallback)}"]
    notes = [line for key in ("globs", "alwaysApply", "paths") for line in raw.get(key, []) if line.lstrip().startswith("#")]
    lines = ["---", *raw.get("", []), *description, *notes, f"globs: \"{','.join(matchers)}\"",
             f"alwaysApply: {'true' if always(keys) else 'false'}", "paths:"]
    lines += [f"  - \"{pattern}\"" for pattern in matchers]
    for key, kept in raw.items():
        if key not in ("", "description", "globs", "alwaysApply", "paths"):
            lines += kept
    return "\n".join(lines) + "\n---\n\n" + body.lstrip("\n")


def heading(body: str, fallback: str) -> str:
    found = H1.search(body)
    return found.group(1).strip() if found else fallback


def raw(path: str) -> bytes | None:
    try:
        with open(os.path.join(ROOT, path), "rb") as handle:
            return handle.read()
    except OSError:
        return None


class Plan:
    def __init__(self, files: list[str], owned: set[str], layer: set[str], refused: dict[str, list[str]]) -> None:
        self.files = files
        self.owned = owned
        self.layer = layer
        self.refused = refused
        self.twins: dict[str, str] = {}
        self.moves: dict[str, str] = {}
        self.folders: dict[str, str] = {}
        self.unmatched: list[str] = []
        self.mentions: list[str] = []
        self.problems: list[str] = []
        self.tracked = agent_links.tracked_rules(Path(ROOT))
        self.taken = {path.casefold(): path for path in own_tree(agent_links.RULES) + sorted(layer)
                      if path.startswith(agent_links.RULES + "/") and path.endswith(".md")}

    def place_rule(self, path: str, root: str) -> None:
        folder, name = posixpath.split(path)
        stem = posixpath.splitext(name)[0]
        place = posixpath.join(agent_links.RULES, posixpath.relpath(folder, root)).removesuffix("/.")
        target = f"{place}/{stem}.md"
        if self.twin(path, target, os.path.isfile):
            self.moves[path] = target
            return
        kit = place == agent_links.RULES and stem.casefold().startswith(KIT_RULE)
        claimant = target if kit else self.taken.setdefault(target.casefold(), path)
        if claimant == path:
            self.moves[path] = target
        else:
            self.problems.append(msg("agent_rules_name_taken", path, claimant, target))

    def twin(self, source: str, target: str, present) -> bool:
        if target in self.refused or linked(target) or not present(os.path.join(ROOT, target)) \
                or any(new == target or new.startswith(target + "/")
                       for new in [*self.folders.values(), *self.moves.values(), *self.layer, *self.owned]):
            return False
        self.twins[source] = target
        return True

    def twin_files(self) -> set[str]:
        return {self.moved(path) for source in self.twins for path in [source, *own_tree(source)] if path in self.moves}

    def differences(self, written: dict[str, str]) -> dict[str, list[str]]:
        found = {}
        for source, target in self.twins.items():
            sources = {self.moves[path]: path for path in [source, *own_tree(source)] if path in self.moves}
            targets = set(own_tree(target)) if os.path.isdir(os.path.join(ROOT, target)) else {target}
            diverged = sorted(path for path in set(sources) ^ targets)
            for final in sorted(set(sources) & targets):
                have, original = raw(final), raw(sources[final])
                composed = written[final].encode("utf-8") if final in written else original
                if have not in (original, composed):
                    diverged.append(final)
            if diverged:
                found[target] = sorted(posixpath.relpath(path, target) if path != target else posixpath.basename(path)
                                       for path in diverged)
        return found

    def skill_taken(self, folder: str) -> bool:
        named = folder.casefold() + "/"
        return (os.path.exists(os.path.join(ROOT, folder))
                or any(f"{target}/".casefold().startswith(named) for target in [*self.folders.values(), *self.moves.values(), *self.layer]))

    def rules(self) -> None:
        for directory in ADAPTER_RULES:
            for path in own_tree(directory):
                if not path.endswith(agent_links.RULE_SUFFIXES) or path not in self.tracked:
                    continue
                if FOLDER_SUFFIX.get(directory, ".md") != ".md" and path.endswith(".md"):
                    self.problems.append(msg("agent_rules_folder_md", path, FOLDER_SUFFIX[directory], agent_links.RULES))
                else:
                    self.place_rule(path, directory)
        for path in own_tree(agent_links.RULES):
            if path.endswith(agent_links.AGENT_SUFFIXES) and path not in self.owned:
                self.place_rule(path, agent_links.RULES)

    def skills(self) -> None:
        for directory in ADAPTER_SKILLS:
            root = os.path.join(ROOT, directory)
            if linked(directory) or not os.path.isdir(root):
                continue
            for name in sorted(os.listdir(root)):
                source = f"{directory}/{name}"
                if not os.path.isdir(os.path.join(ROOT, source)) or linked(source):
                    continue
                target = f"{agent_links.SKILLS}/{name}"
                if target in self.refused:
                    self.problems.append(msg("agent_rules_skill_differs", source, target, ", ".join(self.refused[target])))
                    continue
                if not self.twin(source, target, os.path.isdir) and self.skill_taken(target):
                    self.problems.append(msg("agent_rules_skill_taken", source, target))
                    continue
                self.folders[source] = target
                for path in own_tree(source):
                    self.moves[path] = target + path[len(source):]

    def moved(self, path: str) -> str:
        if path in self.moves:
            return self.moves[path]
        for old, new in self.folders.items():
            if path == old:
                return new
            if path.startswith(old + "/") and not new.endswith(".md"):
                return new + path[len(old):]
        return path


def resolve(folder: str, target: str) -> str:
    return posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(folder, target))


def rewrite_links(text: str, origin: str, final: str, plan: Plan) -> tuple[str, list[tuple[str, int]]]:
    origin_dir, final_dir = posixpath.dirname(origin), posixpath.dirname(final)
    rule = final.startswith(agent_links.RULES + "/")
    placed = set(plan.moves.values())
    lost: list[tuple[str, int]] = []

    def replace(found: re.Match, at: int) -> str:
        opening, target, closing = found.groups()
        if EXTERNAL.match(target):
            return found.group(0)
        path, separator, anchor = target.partition("#")
        if not path:
            return found.group(0)
        resolved = resolve(origin_dir, unquote(path))
        moved = plan.moved(resolved) if resolved in plan.moves or os.path.exists(os.path.join(ROOT, resolved)) else settled(resolved)
        if moved == resolved and origin_dir == final_dir:
            link = found.group(0)
        elif moved == final and anchor:
            link = f"{opening}#{anchor}{closing}"
        else:
            if path.startswith("/"):
                written = "/" + moved
            elif rule and (origin != final or moved != resolved and moved.startswith(agent_links.RULES + "/")):
                written = "../" * final_dir.count("/") + "../" + moved
            else:
                written = posixpath.relpath(moved, final_dir or ".")
            if path.endswith("/") and not written.endswith("/"):
                written += "/"
            if path != unquote(path) or " " in written:
                written = quote(written, safe="/")
            if moved != resolved:
                opening = "[" + renamed_text(opening[1:-2], resolved, moved) + "]("
            link = f"{opening}{written}{separator}{anchor}{closing}"
        if origin != final and moved not in placed and not os.path.exists(os.path.join(ROOT, moved)):
            lost.append((LINK.match(link)[2], text.count("\n", 0, at) + 1))
        return link

    def outside_spans(found: re.Match, start: int) -> str:
        return found.group(0) if found.group(0).startswith("`") else replace(LINK.match(found.group(0)), start + found.start())

    pattern = re.compile(LINK.pattern + "|" + CODE_SPAN.pattern)
    return outside_code(text, lambda part, start: pattern.sub(lambda found: outside_spans(found, start), part)), lost


def plain(path: str) -> str:
    return re.sub(AGENT_SUFFIX.pattern + "$", ".md", path)


def settled(path: str) -> str:
    root = next((root for root in ADAPTER_RULES if path.startswith(root + "/")), "")
    target = agent_links.RULES + plain(path[len(root):]) if root else path
    return target if os.path.isfile(os.path.join(ROOT, target)) else path


def renamed_text(text: str, old: str, new: str) -> str:
    inner = text.strip("`")
    for before, after in ((old, new), (posixpath.basename(old), posixpath.basename(new))):
        if inner == before:
            return text.replace(before, after)
    return text


def outside_code(text: str, change) -> str:
    pieces, last = [], 0
    for code in FENCE.finditer(text):
        pieces += [change(text[last:code.start()], last), code.group(0)]
        last = code.end()
    pieces.append(change(text[last:], last))
    return "".join(pieces)


class Mentions:

    ADAPTER_PATH = re.compile(r"(?<![\w./@-])((?:" + "|".join(map(re.escape, agent_links.FOLDERS)) + r")/(?:rules|skills)(?:/(?:[\w.@+*?-]|\{[^{}/\s]*\})+)*/?)")

    def __init__(self, plan: Plan) -> None:
        self.olds = dict(plan.moves)
        pairs = {**plan.moves, **{old: new for old, new in plan.folders.items() if new.endswith(".md")}}
        self.exact = sorted(((old, new) for old, new in pairs.items() if old != new), key=lambda pair: -len(pair[0]))
        self.roots = ADAPTER_RULES + ADAPTER_SKILLS
        self.moved = any(old.startswith(self.roots) for old in self.olds)

    def __call__(self, text: str) -> str:
        for old, new in self.exact:
            text = re.sub(r"(?<![\w./@-])" + re.escape(old) + r"(?![\w-]|\.\w)", new, text)
        return text

    def left(self, path: str, text: str) -> list[str]:
        if not self.moved:
            return []
        found, head = [], FRONT_MATTER.match(text)
        skipped = head.group(0).count("\n") if head else 0
        for number, line in enumerate(text.splitlines()[skipped:], skipped + 1):
            places = [place for place in self.ADAPTER_PATH.findall(line) if place.rstrip("/").startswith(self.roots)
                      or place.rstrip("/") in self.roots]
            found += [msg("agent_rules_mention", path, number, place) for place in places]
            if any(old.endswith(agent_links.AGENT_SUFFIXES) for old in self.olds):
                found += [msg("agent_rules_mention", path, number, suffix.group(0)) for suffix in AGENT_FORMAT.finditer(line)]
        return found

    def translated(self, pattern: str) -> str:
        for root in ADAPTER_RULES:
            pattern = pattern.replace(root, agent_links.RULES)
        for root in ADAPTER_SKILLS:
            pattern = pattern.replace(root, agent_links.SKILLS)
        return AGENT_SUFFIX.sub(".md", pattern)

    def matchers(self, values: list[str]) -> list[str]:
        result: list[str] = []
        for pattern in values:
            result.append(pattern)
            if any(glob_matches(pattern, old) for old in self.olds if old != self.olds[old]):
                result.append(self.translated(pattern))
        return list(dict.fromkeys(result))


def textual(path: str) -> str | None:
    try:
        if os.path.getsize(os.path.join(ROOT, path)) > 2 * 1024 * 1024:
            return None
        with open(os.path.join(ROOT, path), "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def compose(plan: Plan) -> dict[str, str]:
    plan.unmatched, plan.mentions = [], []
    mentions = Mentions(plan)
    written: dict[str, str] = {}
    twins = plan.twin_files()
    for path in sorted(set(plan.files) | set(plan.moves)):
        if path in plan.owned or path in twins or kit_record(path) or posixpath.basename(path).endswith("ignore") \
                or path not in plan.moves and (manifest.ignored(path) or not path.endswith(agent_links.RULE_SUFFIXES)
                                               and not path.startswith(agent_links.AGENT_DIRS)):
            continue
        original = textual(path)
        if original is None:
            continue
        final = plan.moved(path)
        markdown = path.endswith(agent_links.RULE_SUFFIXES)
        text, lost = rewrite_links(original, path, final, plan) if markdown else (original, [])
        rule = markdown and final.startswith(agent_links.RULES + "/")
        crlf, bom = rule and "\r\n" in text, rule and text.startswith("\ufeff")
        if rule:
            text = text.removeprefix("\ufeff").replace("\r\n", "\n")
            keys, _, body = front_matter(text)
            fallback = posixpath.splitext(posixpath.basename(final))[0]
            body = mentions(body)
            before = matchers_of(keys)
            matchers = mentions.matchers(before)
            if path != final or matchers != before:
                if not before and path.startswith(PLAIN_RULES):
                    keys["alwaysApply"] = "true"
                keys["globs"], keys["paths"] = matchers, matchers
                keys.setdefault("description", heading(body, fallback))
                text = rule_text(keys, chunks(text), body, fallback)
                if not matchers and not always(keys):
                    plan.unmatched.append(final)
            else:
                text = text[:len(text) - len(front_matter(text)[2])] + body
            if crlf:
                text = text.replace("\n", "\r\n")
            if bom and path == final:
                text = "\ufeff" + text
        else:
            text = mentions(text)
        plan.mentions += mentions.left(final, text)
        plan.mentions += [msg("agent_rules_mention", final, line, target) for target, line in lost]
        if text != original or final != path:
            written[final] = text
    return written


def apply(plan: Plan, written: dict[str, str]) -> None:
    twins = plan.twin_files()
    written = {path: text for path, text in written.items() if path not in twins}
    for old, new in plan.moves.items():
        if new not in written and new not in twins:
            os.makedirs(os.path.dirname(os.path.join(ROOT, new)), exist_ok=True)
            shutil.copy2(os.path.join(ROOT, old), os.path.join(ROOT, new))
    for path, text in written.items():
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    gone = [old for old, new in plan.moves.items() if old != new]
    linked_paths = [path for path in gone if path.startswith(tuple(f"{folder}/" for folder in ADAPTER_RULES))]
    if linked_paths:
        git_run("rm", "--cached", "-q", "--ignore-unmatch", "--", *linked_paths, cwd=ROOT)
    for path in gone:
        target = os.path.join(ROOT, path)
        if os.path.isdir(target) and not agent_links.linked(target):
            shutil.rmtree(target)
        elif os.path.lexists(target):
            os.remove(target)
        folder = os.path.dirname(target)
        while folder != ROOT and os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
            folder = os.path.dirname(folder)


def planned(files: list[str], owned: set[str], layer: set[str]) -> Plan:
    refused: dict[str, list[str]] = {}
    while True:
        plan = Plan(files, owned, layer, refused)
        plan.rules()
        plan.skills()
        found = {} if plan.problems else plan.differences(compose(plan))
        if not found:
            return plan
        refused.update(found)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root")
    parser.add_argument("--layer", action="store_true")
    args = parser.parse_args()
    plan = planned([path for path in listed() if not template_content(path)], kit_owned(), set(sys.stdin.read().splitlines()) if args.layer else set())
    for problem in plan.problems:
        print(problem, file=sys.stderr)
    if plan.problems:
        print(msg("agent_rules_stopped", len(plan.problems)), file=sys.stderr)
        return 1
    if not plan.moves:
        return 0
    written = compose(plan)
    for path in plan.unmatched:
        print(msg("agent_rules_no_matchers", path), file=sys.stderr)
    for line in plan.mentions:
        print(line)
    if args.dry_run:
        print(msg("agent_rules_dry_run"))
        return 0
    apply(plan, written)
    if MANIFEST in written:
        print(msg("agent_rules_manifest", MANIFEST))
    return 0


if __name__ == "__main__":
    sys.exit(main())
