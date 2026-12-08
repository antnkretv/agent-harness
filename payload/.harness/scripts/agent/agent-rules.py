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
import manifest  # noqa: E402
if "--root" in sys.argv[:-1]:
    manifest.set_root(sys.argv[sys.argv.index("--root") + 1])
from ci_common import CODE_SPAN, ROOT, kit_owned, listed, msg, template_content  # noqa: E402
from git_command import git_run  # noqa: E402

ADAPTER_RULES = tuple(f"{folder}/rules" for folder in sorted(agent_links.AGENT_FOLDERS.values()))
ADAPTER_SKILLS = tuple(f"{folder}/skills" for folder in sorted(agent_links.agent_folders(Path(ROOT))))
RULE_SUFFIXES = (".md", ".mdc")
CURSOR_RULES = ".cursor/rules"
KIT_RULE = "ah-"
SKILL_COPY = "harness-"
CURSOR_FORMAT = re.compile(r"(?<![\w./-])\.mdc\b")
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
        self.removed: list[str] = []
        self.unmatched: list[str] = []
        self.problems: list[str] = []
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
                if not path.endswith(RULE_SUFFIXES) or agent_links.placed(Path(ROOT, path), Path(ROOT)):
                    continue
                if directory == CURSOR_RULES and path.endswith(".md"):
                    self.problems.append(msg("agent_rules_cursor_md", path, agent_links.RULES))
                else:
                    self.place_rule(path, directory)
        for path in own_tree(agent_links.RULES):
            if path.endswith(".mdc") and path not in self.owned:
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
                if name.startswith(SKILL_COPY):
                    self.removed.append(source)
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


def rewrite_links(text: str, origin: str, final: str, plan: Plan) -> str:
    origin_dir, final_dir = posixpath.dirname(origin), posixpath.dirname(final)
    rule = final.startswith(agent_links.RULES + "/")

    def replace(found: re.Match) -> str:
        opening, target, closing = found.groups()
        if EXTERNAL.match(target):
            return found.group(0)
        path, separator, anchor = target.partition("#")
        if not path:
            return found.group(0)
        resolved = resolve(origin_dir, unquote(path))
        moved = plan.moved(resolved) if resolved in plan.moves or os.path.exists(os.path.join(ROOT, resolved)) else settled(resolved)
        if moved == resolved and origin_dir == final_dir:
            return found.group(0)
        if moved == final and anchor:
            return f"{opening}#{anchor}{closing}"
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
        return f"{opening}{written}{separator}{anchor}{closing}"

    def outside_spans(found: re.Match) -> str:
        return found.group(0) if found.group(0).startswith("`") else replace(LINK.match(found.group(0)))

    return outside_code(text, lambda part: re.sub(LINK.pattern + "|" + CODE_SPAN.pattern, outside_spans, part))


def settled(path: str) -> str:
    root = next((root for root in ADAPTER_RULES if path.startswith(root + "/")), "")
    target = agent_links.RULES + re.sub(r"\.mdc$", ".md", path[len(root):]) if root else path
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
        pieces += [change(text[last:code.start()]), code.group(0)]
        last = code.end()
    pieces.append(change(text[last:]))
    return "".join(pieces)


class Mentions:

    ADAPTER_PATH = re.compile(r"(?<![\w./@-])((?:\.cursor|\.claude|\.codex)/(?:rules|skills)(?:/(?:[\w.@+*?-]|\{[^{}/\s]*\})+)*)")

    def __init__(self, plan: Plan, after: set[str]) -> None:
        self.plan = plan
        self.after = after
        self.olds = dict(plan.moves)
        rules = {old: new for old, new in self.olds.items() if old.startswith(ADAPTER_RULES + (agent_links.RULES,))
                 and new.startswith(agent_links.RULES + "/")}
        names: dict[str, list[str]] = {}
        for old, new in rules.items():
            names.setdefault(posixpath.basename(old), []).append(new)
        remaining = {posixpath.basename(path) for path in after}
        self.names = {name: news[0] for name, news in names.items()
                      if len(news) == 1 and name not in remaining and name != posixpath.basename(news[0])}
        self.rules_moved = any(old.startswith(ADAPTER_RULES) for old in self.olds)
        pairs = {**plan.moves, **{old: new for old, new in plan.folders.items() if new.endswith(".md")}}
        self.exact = sorted(((old, new) for old, new in pairs.items()
                             if old != new and not old.startswith(ADAPTER_RULES + ADAPTER_SKILLS)),
                            key=lambda pair: -len(pair[0]))
        self.vacated = {root for root in ADAPTER_RULES + ADAPTER_SKILLS
                        if not any(path.startswith(root + "/") and not agent_links.placed(Path(ROOT, path), Path(ROOT)) for path in after)
                        and any(old.startswith(root + "/") for old in self.olds)}

    def path(self, found: re.Match) -> str:
        place = found.group(1)
        tail = place[len(place.rstrip(".,")):]
        return self.place(place[:len(place) - len(tail)]) + tail

    def place(self, place: str) -> str:
        bare = place.rstrip("/")
        moved = self.plan.moved(bare)
        if moved != bare:
            return moved + place[len(bare):]
        if bare in self.vacated:
            return (agent_links.RULES if bare.endswith("rules") else agent_links.SKILLS) + place[len(bare):]
        if self.rules_moved and bare.startswith(ADAPTER_RULES):
            if any(char in bare for char in "*?{"):
                root = next(root for root in ADAPTER_RULES if bare.startswith(root))
                return agent_links.RULES + re.sub(r"\.mdc\b", ".md", bare[len(root):]) + place[len(bare):]
            named = self.names.get(posixpath.basename(bare))
            if named:
                return named
        return place

    def __call__(self, text: str) -> str:
        text = self.ADAPTER_PATH.sub(self.path, text)
        for old, new in self.exact:
            text = re.sub(r"(?<![\w./@-])" + re.escape(old) + r"(?![\w-]|\.\w)", new, text)
        for name, new in self.names.items():
            text = re.sub(r"(?<![\w./@-])" + re.escape(name) + r"(?![\w-]|\.\w)", posixpath.basename(new), text)
        return text

    def matchers(self, values: list[str]) -> list[str]:
        result: list[str] = []
        added: list[str] = []
        for pattern in values:
            hits = [old for old in self.olds if agent_links.glob_matches(pattern, old)]
            rewritten = self(pattern)
            alive = any(agent_links.glob_matches(rewritten, path) for path in self.after)
            if alive or not hits:
                result.append(rewritten)
            added += [self.olds[old] for old in hits]
        for new in added:
            if not any(agent_links.glob_matches(pattern, new) for pattern in result):
                result.append(new)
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
    plan.unmatched = []
    olds = {old for old in plan.moves}
    after = (set(plan.files) - olds) | set(plan.moves.values())
    mentions = Mentions(plan, after)
    written: dict[str, str] = {}
    twins = plan.twin_files()
    for path in sorted(set(plan.files) | set(plan.moves)):
        if (path in plan.owned or path in twins or path == ".harness/project/lock.json"
                or posixpath.basename(path).endswith("ignore")):
            continue
        original = textual(path)
        if original is None:
            continue
        final = plan.moved(path)
        markdown = path.endswith((".md", ".mdc"))
        text = rewrite_links(original, path, final, plan) if markdown else original
        rule = markdown and final.startswith(agent_links.RULES + "/")
        crlf, bom = rule and "\r\n" in text, rule and text.startswith("\ufeff")
        if rule:
            text = text.removeprefix("\ufeff").replace("\r\n", "\n")
            keys, _, body = front_matter(text)
            fallback = posixpath.splitext(posixpath.basename(final))[0]
            body = mentions(body)
            if path != final:
                body = CURSOR_FORMAT.sub(".md", body)
            before = matchers_of(keys)
            matchers = mentions.matchers(before)
            if path != final or matchers != before:
                if not before and path.startswith(".claude/"):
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
    gone = [old for old, new in plan.moves.items() if old != new] + plan.removed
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
    parser = argparse.ArgumentParser(description=msg("rules_cli"))
    parser.add_argument("--dry-run", action="store_true", help=msg("rules_cli_dry_run"))
    parser.add_argument("--root", help=msg("rules_cli_root"))
    parser.add_argument("--layer", action="store_true", help=msg("rules_cli_layer"))
    args = parser.parse_args()
    plan = planned([path for path in listed() if not template_content(path)], kit_owned(), set(sys.stdin.read().splitlines()) if args.layer else set())
    for problem in plan.problems:
        print(problem, file=sys.stderr)
    if plan.problems:
        print(msg("agent_rules_stopped", len(plan.problems)), file=sys.stderr)
        return 1
    if not (plan.moves or plan.removed):
        return 0
    written = compose(plan)
    twins = plan.twin_files()
    for old, new in sorted(plan.moves.items()):
        print(msg("agent_rules_twin", old, new) if new in twins else msg("agent_rules_moved", old, new))
    for path in plan.removed:
        print(msg("agent_rules_removed", path))
    changed = sorted(path for path in written if path not in plan.moves.values() and path not in twins)
    for path in changed:
        print(msg("agent_rules_links", path))
    for path in plan.unmatched:
        print(msg("agent_rules_no_matchers", path))
    if args.dry_run:
        print(msg("agent_rules_dry_run"))
        return 0
    apply(plan, written)
    if MANIFEST in written:
        print(msg("agent_rules_manifest", MANIFEST))
    return 0


if __name__ == "__main__":
    sys.exit(main())
