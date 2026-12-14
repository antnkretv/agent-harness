#!/usr/bin/env python3
from __future__ import annotations

import argparse
import functools
import json
import os
import re
import string
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import script_paths  # noqa: E402,F401
from ci_common import ROOT, UNCHECKED, bash, git, git_run, harness_file, msg, required  # noqa: E402
from manifest import session_folder  # noqa: E402
import template_files  # noqa: E402
import text_data  # noqa: E402
import text_forms  # noqa: E402
from text_primitives import Violation, line_of  # noqa: E402

FOLDER = text_forms.FOLDER
REGISTRY = FOLDER + "variables.json"
KIT_PREFIX = ".harness/kit/"
PROMPTS = KIT_PREFIX + "prompts/"
OLD = re.compile(r"\{\{[A-Z][A-Z0-9_]*\}\}")
PRINTF = re.compile(r"%s")
INLINE = re.compile(r"`[^`\n]*`")
INLINE_SPLIT = re.compile(f"({INLINE.pattern})")
PROMPT_CALL = re.compile(r"""\btext_templates\.prompt\(\s*["']([^"']+)["']""")
TEMPLATES = text_forms.TEMPLATES
NAME = template_files.NAME
COMMENT = re.compile(r"<!--.*?-->")
FIELDS = {"about", "form", "prompt", "required"}
PARTS = "parts/"
KEY = re.compile(r"""["']([A-Z][A-Za-z0-9]*)["']""")
FORMS = text_forms.FORMS
CALL = re.compile(r"""\btext_templates\.render\(\s*["']([^"']+)["']""")
COMMAND = re.compile(r"\btext_templates\.py render ([a-z0-9-]+/[a-z0-9-]+)")
RUNTIME = {"ChangeLink", "SHA", "ChangeIssues", "ChangeStats", "ChangeAttribution", "ChangeReports", "SessionLink", "SessionModel"}
REPORTS = ("report/simplify", "report/self-check")
PUBLISHED = ("comment/", "issue/")
DESCRIPTION = "change/description"
COMMIT = "commit/message"
TITLES = (template_files.COMMIT_TITLE, template_files.ISSUE_TITLE, template_files.BRANCH_NAME)
FORBIDDEN = ("%s", "{{", "<!--", "](${")

ROOTED = re.compile(r"\]\(/([^)\s#]+)")


class Text(string.Template):
    flags = 0
    pattern = (r"\$\{(?P<braced>" + NAME.pattern + r")\}"
               r"|(?P<escaped>(?!))|(?P<named>(?!))|(?P<invalid>(?!))")


class Prompt(string.Template):
    flags = 0
    pattern = (r"\$\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)\}"
               r"|(?P<escaped>(?!))|(?P<named>(?!))|(?P<invalid>(?!))")


def fill(text: str, values: Mapping[str, object], env: Mapping[str, str] | None = None) -> str:
    def value(found: re.Match) -> str:
        name = found.group("braced")
        if name in values:
            return str(values[name])
        if env is not None and name.isupper() and name in env:
            return env[name]
        raise ValueError(msg("prompt_value_missing", name))

    return Prompt.pattern.sub(value, text)


def prompt(name: str, values: Mapping[str, object] | None = None) -> str:
    return prompt_file(PROMPTS + name + ".md", values)


def prompt_file(path: str, values: Mapping[str, object] | None = None) -> str:
    local = os.path.join(os.path.dirname(TEMPLATES), path.removeprefix(KIT_PREFIX))
    try:
        with open(local, encoding="utf-8") as handle:
            text = handle.read().rstrip("\n")
    except OSError:
        raise ValueError(msg("prompt_missing", path)) from None
    return fill(text, values or {})


@functools.lru_cache(maxsize=None)
def source(template: str) -> str:
    try:
        return template_files.read(template)
    except OSError:
        raise ValueError(msg("template_missing", template)) from None


@functools.lru_cache(maxsize=None)
def catalog() -> dict:
    with open(os.path.join(TEMPLATES, os.path.basename(REGISTRY)), encoding="utf-8") as handle:
        return registry(handle.read())


def variables() -> dict[str, dict]:
    return catalog().get("variables", {})


def render(template: str, values: Mapping[str, object]) -> str:
    lines, dropped, kept, lost = [], False, False, False
    for line in source(template).split("\n"):
        used = template_files.names(line)
        current = {}
        for name in used:
            if name not in values:
                raise ValueError(msg("template_value_missing", template, name))
            current[name] = str(values[name])
        if used and not any(current.values()):
            dropped = lost = True
            continue
        if dropped and not line and lines and not lines[-1]:
            continue
        dropped = False
        lines.append(Text(line).substitute(current))
        kept = kept or bool(used)
    if template.startswith(PARTS) and lost and not kept:
        return ""
    while dropped and lines and lines[-1] in ("", "---"):
        lines.pop()
    return "\n".join(lines)


@functools.lru_cache(maxsize=None)
def choices() -> dict[str, dict[str, str]]:
    return {"NoteType": {"reply": msg("note_type_reply"), "progress": msg("note_type_progress"),
                         "review": msg("note_type_review"), "alert": msg("note_type_alert"),
                         "release": msg("note_type_release")},
            "RoundResult": {"approve": msg("round_result_approve"), "changes": msg("round_result_changes")},
            "LocalReason": {"direct": "", "unavailable": msg("local_reason_unavailable")}}


def local_round(mark: str, key: str) -> str:
    reason = choice("LocalReason", key)
    return f"{mark}: {reason}" if reason else mark


def choice(name: str, key: str) -> str:
    found = choices()[name]
    if key not in found:
        raise ValueError(msg("template_value_choice", name, key, ", ".join(found)))
    return found[key]


def mark(template: str, values: Mapping[str, object]) -> str:
    try:
        return text_data.mark(template, values)
    except ValueError:
        raise ValueError(msg("template_mark_value", template)) from None


def published(template: str, text: str, data: Mapping[str, object] | None = None, *after: str) -> str:
    from authorship import sign

    return sign("\n\n".join([text, mark(template, {**(data or {}), "Digest": text_data.digest(text)}), *after]) + "\n")


def registry(text: str) -> dict:
    return json.loads(text) if text else {}


def calls(files: Mapping[str, str], code: re.Pattern = CALL, docs: re.Pattern | None = COMMAND
          ) -> dict[str, list[tuple[str, int]]]:
    found: dict[str, list[tuple[str, int]]] = {}
    for path, text in files.items():
        pattern = code if path.endswith(".py") else docs if path.endswith(".md") else None
        if pattern and "text_templates" in text:
            for call in pattern.finditer(text):
                found.setdefault(call.group(1), []).append((path, line_of(text, call.start(1))))
    return found


def templates(files: Mapping[str, str], forms: bool = False, named: frozenset[str] = frozenset()) -> dict[str, tuple[str, str]]:
    found = {path[len(FOLDER):-len(".md")]: (path, text) for path, text in files.items()
             if path.startswith(FOLDER) and path.endswith(".md")}
    return {name: entry for name, entry in found.items() if (name.startswith(FORMS) or name in named) == forms}


def form_names(declared: Mapping) -> frozenset[str]:
    return frozenset(str(entry["form"]) for entry in declared.values() if isinstance(entry, dict) and entry.get("form"))


def surface(files: Mapping[str, str]) -> list[Violation]:
    found = []
    text = files.get(REGISTRY, "")
    try:
        data = registry(text)
    except ValueError as error:
        return [Violation(REGISTRY, 1, msg("template_registry_unread"), str(error))]
    declared = data.get("variables", {})
    named = form_names(declared)
    shipped = templates(files, named=named)
    kit_forms = templates(files, forms=True, named=named)
    style = data.get("style")
    if style is not None and not requirement(files, str(style)):
        found.append(Violation(REGISTRY, line_of(text, text.find('"style"')), msg("template_style_missing"),
                               str(style)))
    called = calls(files)
    for template, places in called.items():
        if template not in shipped:
            found += [Violation(path, line, msg("template_call_missing"), template) for path, line in places]
    used = {name for given in data.get("overrides", {}).values() for name in given}
    keys = {key for path, body in files.items() if path.endswith(".py") for key in KEY.findall(body)}
    for template, (path, body) in shipped.items():
        if template not in called:
            found.append(Violation(path, 1, msg("template_uncalled"), template))
        for number, line in enumerate(body.split("\n"), 1):
            for name in template_files.names(line):
                used.add(name)
                if name not in declared and name not in keys:
                    found.append(Violation(path, number, msg("template_variable_undeclared"), name))
            for token in FORBIDDEN:
                if token in line:
                    found.append(Violation(path, number, msg("template_forbidden"), token))
    asked = calls(files, PROMPT_CALL, None)
    for name, places in asked.items():
        if PROMPTS + name + ".md" not in files:
            found += [Violation(path, line, msg("prompt_call_missing"), name) for path, line in places]
    for path, body in prompts(files).items():
        used.update(template_files.names(body))
        for number, (line, inside) in enumerate(text_forms.fenced(body.split("\n")), 1):
            found.extend(Violation(path, number, msg("template_variable_undeclared"), name)
                         for name in template_files.names(line)
                         if not name.isupper() and name not in declared and name not in keys)
            prose = "" if inside else INLINE.sub("", line)
            found.extend(Violation(path, number, msg("prompt_placeholder_old"), token.group(0))
                         for token in [*OLD.finditer(line), *PRINTF.finditer(prose)])
    for name, entry in declared.items():
        number = line_of(text, text.find(f'"{name}"'))
        if not NAME.fullmatch(name):
            found.append(Violation(REGISTRY, number, msg("template_variable_name"), name))
        if not isinstance(entry, dict) or not entry.get("about") or not entry.get("prompt") or set(entry) - FIELDS or (
                entry.get("required", True) is not True):
            found.append(Violation(REGISTRY, number, msg("template_variable_entry"), name))
        if name not in used:
            found.append(Violation(REGISTRY, number, msg("template_variable_unused"), name))
        prompt = entry.get("prompt") if isinstance(entry, dict) else None
        if prompt is not None and not requirement(files, str(prompt)):
            found.append(Violation(REGISTRY, number, msg("template_prompt_missing"), str(prompt)))
        form = str(entry.get("form", "")) if isinstance(entry, dict) else ""
        if form and text_forms.FILL not in kit_forms.get(form, ("", ""))[1]:
            found.append(Violation(REGISTRY, number, msg("template_form_kit_missing"), form))
    found += [Violation(path, 1, msg("template_form_unnamed"), name)
              for name, (path, _) in kit_forms.items() if name not in named]
    return found + project_problems(files)


def project_problems(files: Mapping[str, str]) -> list[Violation]:
    allowed, forms, found = template_files.overrides(), form_names(variables()), []
    for path, body in sorted(files.items()):
        if not path.startswith(template_files.PROJECT):
            continue
        name = path[len(template_files.PROJECT):].removesuffix(".md")
        if not path.endswith(".md") or name not in allowed:
            found.append(Violation(path, 1, msg("template_project_path"), ", ".join(allowed)))
            continue
        form = name in forms or text_forms.FILL in body
        for number, line in enumerate(body.split("\n"), 1):
            found += [Violation(path, number, msg("template_project_variable", name), variable)
                      for variable in template_files.names(line) if variable not in allowed[name]]
            found += [Violation(path, number, msg("template_forbidden"), token)
                      for token in FORBIDDEN if token in line and not (form and token == "<!--")]
            found += [Violation(path, number, msg("template_project_markup", name), comment)
                      for comment in COMMENT.findall(line) if form and comment != text_forms.FILL
                      and not text_forms.RULE.match(comment) and not text_forms.WHEN.fullmatch(" " + comment)]
        if form and text_forms.FILL not in body:
            found.append(Violation(path, 1, msg("template_form_unmarked", path), name))
        elif form and (unknown := text_forms.unknown_keys(body)):
            found.append(Violation(path, 1, msg("template_form_when_unknown", path, ", ".join(sorted(unknown))), name))
    return found


def prompts(files: Mapping[str, str]) -> dict[str, str]:
    return {path: text for path, text in files.items() if path.endswith(".md") and path.startswith(PROMPTS)}


def headings(lines: list[str]):
    from process_validation import anchor

    fenced = False
    for number, line in enumerate(lines):
        fenced ^= line.startswith("```")
        if not fenced and line.startswith("#"):
            yield number, len(line) - len(line.lstrip("#")), anchor(line)


def requirement(files: Mapping[str, str], link: str) -> bool:
    path, _, target = link.partition("#")
    return bool(target) and any(name == target for _, _, name in headings(files.get(path, "").split("\n")))


def section(link: str) -> str:
    path, _, target = link.partition("#")
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            lines = handle.read().split("\n")
    except OSError:
        return ""
    found = list(headings(lines))
    start = next(((number, depth) for number, depth, name in found if name == target), None)
    if start is None:
        return ""
    end = next((number for number, depth, _ in found if number > start[0] and depth <= start[1]), len(lines))
    return "\n".join(lines[start[0] + 1:end]).strip()


def tree() -> dict[str, str]:
    from text_scan import read, tracked

    return {path: read(path) for path in tracked() if path.endswith((".py", ".md"))}


def command_list(_args: argparse.Namespace) -> int:
    files = tree()
    called = calls(files)
    for template, (_path, text) in sorted(templates(files, named=form_names(variables())).items()):
        places = ", ".join(f"{path}:{line}" for path, line in called.get(template, []))
        listed = ", ".join(dict.fromkeys(template_files.names(text)))
        print(msg("template_list_line", template, listed or msg("value_absent"), places or msg("value_absent")))
    return 0


def command_show(args: argparse.Namespace) -> int:
    text = source(args.template)
    declared = variables()
    print(text)
    print()
    shown: set[str] = set()
    for name in dict.fromkeys(template_files.names(text)):
        if name in choices():
            print(msg("template_show_values", name,
                      ", ".join(f"{key} - {text}" for key, text in choices()[name].items())))
        elif name in declared:
            print(requirement_text(name, declared[name]["prompt"] not in shown))
            shown.add(declared[name]["prompt"])
    if any(name in declared for name in template_files.names(text)):
        print("\n" + manner())
    return 0


def requirement_text(name: str, full: bool = True) -> str:
    entry = variables()[name]
    if not full:
        return msg("template_show_agent_seen", name, entry["about"], entry["prompt"])
    return msg("template_show_agent", name, entry["about"], entry["prompt"]) + "\n" + section(entry["prompt"]) + "\n"


def manner() -> str:
    link = catalog().get("style")
    return msg("template_show_style", link) + "\n" + section(link) + "\n" if link else ""


def command_form(args: argparse.Namespace) -> int:
    spec = variables().get(args.name, {}).get("form")
    if not spec:
        raise ValueError(msg("template_form_unknown", args.name))
    emit(args.out, text_forms.skeleton(spec), args.name, fresh=True)
    print(requirement_text(args.name) + "\n" + manner(), file=sys.stderr)
    return 0


def task_report(tree: str, template: str, branch: str, head: str, round_: int | None = None) -> tuple[str, dict]:
    folder = session_folder(Path(tree))
    found = sorted(folder.glob(template.replace("/", "-") + "-*.md"), key=lambda path: path.stat().st_mtime, reverse=True) \
        if folder.is_dir() else []
    for path in found:
        data = text_data.marked(path.read_text(encoding="utf-8"), template)
        if (data.get("SHA") and data.get("Branch") == branch and (round_ is None or data.get("Round") == str(round_))
                and git_run("merge-base", "--is-ancestor", data["SHA"], head, cwd=tree, check=False).returncode == 0):
            return str(path), data
    return "", {}


def form_text(name: str, body: str) -> str:
    return text_forms.located(variables()[name]["form"])[1].strip().replace(text_forms.FILL, body)


def write_report(tree: str, path: str, template: str, data: Mapping[str, str], text: str) -> str:
    folder = session_folder(Path(tree))
    folder.mkdir(parents=True, exist_ok=True)
    path = path or str(folder / f"{template.replace('/', '-')}-{text_data.digest(text + data['SHA'])[:12]}.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text + "\n\n" + mark(template, {**data, "Digest": text_data.digest(text)}) + "\n")
    return path


def emit(out: str | None, text: str, name: str, fresh: bool = False) -> None:
    target = Path(out) if out else session_folder(Path(ROOT)) / f"{name.replace('/', '-')}-{text_data.digest(text)[:12]}.md"
    if not out:
        target.parent.mkdir(parents=True, exist_ok=True)
    written, number = target, 1
    while True:
        try:
            with open(written, "x" if fresh else "w", encoding="utf-8") as handle:
                handle.write(text)
            break
        except FileExistsError:
            number += 1
            written = target.with_name(f"{target.stem}-{number}{target.suffix}")
    if not out or written != target:
        print(written)


def pairs(items: list[str], read: bool) -> dict[str, str]:
    found = {}
    for item in items:
        name, sep, value = item.partition("=")
        if not sep or not NAME.fullmatch(name):
            raise ValueError(msg("template_value_pair", item))
        if read:
            try:
                with open(value, encoding="utf-8") as handle:
                    value = handle.read()
            except OSError as error:
                raise ValueError(msg("template_value_file", name, error)) from None
        found[name] = value.strip()
    return found


def runtime(args: argparse.Namespace, used: set[str]) -> tuple[dict[str, str], dict[str, str], str]:
    found = {"ChangeAttribution": args.attribution} if args.attribution is not None and "ChangeAttribution" in used else {}
    if args.change is not None:
        import forge

        found["ChangeLink"] = forge.change_link(args.change)
    if args.commit:
        found["SHA"] = git("rev-parse", "--verify", "--quiet", args.commit + "^{commit}", check=False)
        if not found["SHA"]:
            raise ValueError(msg("template_commit_unknown", args.commit))
    import change_cost

    state = change_cost.current() if used & {"SessionModel", "ChangeStats"} else {}
    if used & {"SessionLink", "SessionModel"}:
        from agent_provider import session_link, session_model

        try:
            found["SessionLink"], found["SessionModel"] = session_link(), session_model(state)
        except RuntimeError as error:
            raise ValueError(str(error)) from None
    data = {key: value for key, value in found.items() if key not in ("SessionLink", "SessionModel")}
    published = ""
    if args.change is not None and used & {"ChangeIssues", "ChangeStats", "ChangeAttribution"}:
        try:
            published = forge.change_body(args.change) or ""
        except RuntimeError as error:
            raise ValueError(str(error)) from None
    if "ChangeAttribution" in used and "ChangeAttribution" not in found and published:
        if previous := change_cost.marked(published, args.template).get("ChangeAttribution"):
            found["ChangeAttribution"] = data["ChangeAttribution"] = previous

    head, tail = change_cost.parts(published)
    if "ChangeIssues" in used:
        import tracker

        links: dict[str, bool] = {}
        if head and not (args.issue or args.refs):
            from markdown_text import without_code

            for line in without_code(head).splitlines():
                found_refs = tracker.references(line)
                item = found_refs[0] if len(found_refs) == 1 else None
                if item and line.strip() in (item.phrase, tracker.link_phrase(item.number, item.closing)):
                    links[item.number] = links.get(item.number, False) or item.closing
        links.update(dict.fromkeys(args.refs, False))
        links.update(dict.fromkeys(args.issue, True))
        if links:
            found["ChangeIssues"] = "\n".join(tracker.link_phrase(key, closing)
                                              for closing in (True, False) for key in links if links[key] is closing)
    if "ChangeReports" in used:
        head, branch = git("rev-parse", "HEAD"), git("branch", "--show-current")
        found["ChangeReports"] = "\n\n".join(
            text_data.unmarked(Path(path).read_text(encoding="utf-8")).strip()
            for path, _ in (task_report(ROOT, name, branch, head) for name in REPORTS) if path)
    if "ChangeStats" in used and (state or published):
        key = change_cost.key(state) if state else ""
        try:
            kept = change_cost.kept(published) if published else None
            if state and (not kept or kept[0] == key and change_cost.missing(kept[1])):
                from agent_provider import session_link

                kept = key, {**change_cost.dev(state, args.change), "link": session_link()}
            elif state and kept[0] == key:
                kept = key, change_cost.reread(state, kept[1])
        except RuntimeError as error:
            raise ValueError(str(error)) from None
        if kept:
            session, item = kept
            found["ChangeStats"] = change_cost.stats(item)
            data.update(Session=session, Dev=json.dumps(item, sort_keys=True))
    if args.template == DESCRIPTION:
        data["SHA"] = git("rev-parse", "HEAD")
    return found, data, tail if args.template == DESCRIPTION else ""


def linked(text: str, change: bool) -> str:
    import forge

    ref = git("rev-parse", "HEAD") if change else required("git.settings.baseBranch")
    tree = ref if change else f"origin/{ref}"

    def absolute(found: re.Match) -> str:
        if git_run("cat-file", "-e", f"{tree}:{found.group(1)}", check=False).returncode:
            return found.group(0)
        url = forge.file_url(ref, found.group(1))
        return f"]({url}" if url else found.group(0)

    def prose(line: str) -> str:
        parts = INLINE_SPLIT.split(line)
        return "".join(part if index % 2 else ROOTED.sub(absolute, part) for index, part in enumerate(parts))

    lines = text_forms.fenced(text.splitlines())
    return "\n".join(line if inside else prose(line) for line, inside in lines)


def trailed(text: str, key: str, value: str) -> str:
    return git("interpret-trailers", "--if-exists", "doNothing", "--trailer", f"{key}: {value}", input=text + "\n")


def commit_refusal(text: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        message = os.path.join(folder, "COMMIT_EDITMSG")
        with open(message, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        done = subprocess.run([bash(), harness_file("scripts/check/commit-format.sh"), message], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode in (0, UNCHECKED):
        sys.stderr.write(done.stderr)
        return ""
    return done.stderr.strip()


def value_problem(template: str, name: str, value: str, known: bool) -> str:
    if not known:
        return msg("template_value_agent", template, name)
    return msg("template_value_empty", template, name) if variables().get(name, {}).get("required") and not value else ""


def command_title(args: argparse.Namespace) -> int:
    allowed, declared = template_files.overrides()[args.template], variables()
    given = {**pairs(args.set, False), **pairs(args.set_file, True)}
    problems = [found for name, value in given.items()
                if (found := value_problem(args.template, name, value, name in allowed and name in declared))]
    if problems:
        raise ValueError("\n".join(problems))
    if args.template == template_files.BRANCH_NAME:
        import tracker

        title = tracker.branch_name(given.get("Type", ""), given.get("Slug", ""), given.get("IssueKey", ""))
        fits = (tracker.active().branch_issue(title) or "") == given.get("IssueKey", "") \
            and tracker.active().branch_parts(title) is not None
    else:
        if args.template == template_files.COMMIT_TITLE:
            given["IssueKey"] = template_files.branch_issue() or ""
        title = template_files.render_title(args.template, given)
        fits = template_files.title_match(args.template, title, stored=False) is not None
    if not fits:
        raise ValueError(msg("template_title_mismatch", args.template, title))
    emit(args.out, title + "\n", args.template) if args.out else print(title)
    return 0


def command_render(args: argparse.Namespace) -> int:
    if args.template in TITLES:
        return command_title(args)
    used = set(template_files.names(source(args.template)))
    declared = variables()
    given = {**pairs(args.set, False), **pairs(args.set_file, True)}
    problems = []
    for name in given:
        entry = declared.get(name, {})
        if found := value_problem(args.template, name, given[name], name in used and bool(entry or name in choices())):
            problems.append(found)
            continue
        try:
            if name in choices():
                given[name] = choice(name, given[name])
            elif entry.get("form"):
                given[name] = text_forms.conform(name, entry["form"], given[name])
        except ValueError as error:
            problems.append(str(error))
            continue
        given[name] = text_data.inert(given[name])
    if problems:
        raise ValueError("\n".join(problems))
    known, data, tail = runtime(args, used)
    values = {**{name: "" for name in used & RUNTIME}, **known, **given}
    text = render(args.template, values)
    if args.template == DESCRIPTION or args.template.startswith(PUBLISHED):
        text = linked(text, args.template == DESCRIPTION)
    if args.template == COMMIT and args.change is not None:
        import forge

        if url := forge.change_url(args.change):
            text = trailed(text, "PR", url)
    body = text + "\n"
    if args.template.startswith(PUBLISHED):
        body = published(args.template, text, data)
    elif args.template == DESCRIPTION:
        record = mark(args.template, {**data, "Digest": text_data.digest(text)})
        body = text + "\n\n" + record + ("\n\n" + tail if tail else "") + "\n"
    if args.template == COMMIT and (refusal := commit_refusal(body)):
        raise ValueError(refusal)
    emit(args.out, body, args.template)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list").set_defaults(run=command_list)
    show = commands.add_parser("show")
    show.add_argument("template")
    show.set_defaults(run=command_show)
    blank = commands.add_parser("form")
    blank.add_argument("name", metavar="ИМЯ")
    blank.add_argument("--out")
    blank.set_defaults(run=command_form)
    draft = commands.add_parser("render")
    draft.add_argument("template")
    draft.add_argument("--set", action="append", default=[], metavar="ИМЯ=ТЕКСТ")
    draft.add_argument("--set-file", action="append", default=[], metavar="ИМЯ=ФАЙЛ")
    draft.add_argument("--change", type=int)
    draft.add_argument("--commit")
    draft.add_argument("--issue", action="append", default=[], metavar="ЗАДАЧА")
    draft.add_argument("--refs", action="append", default=[], metavar="ЗАДАЧА")
    draft.add_argument("--attribution", metavar="СТРОКА")
    draft.add_argument("--out")
    draft.set_defaults(run=command_render)
    args = parser.parse_args()
    try:
        return args.run(args)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
