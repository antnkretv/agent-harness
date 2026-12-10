from __future__ import annotations

import functools
import json
import os
import re
import sys

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from manifest import KIT, root  # noqa: E402

PROJECT = ".harness/project/templates/"
NAME = re.compile(r"[A-Z][A-Za-z0-9]*")
VARIABLE = re.compile(r"\$\{(" + NAME.pattern + r")\}")
OPENERS, CLOSERS, SEPARATORS = "([{", ")]}", " -_/"
COMMIT_TITLE, ISSUE_TITLE, BRANCH_NAME = "commit/title", "issue/title", "branch/name"
REQUIRED = ("Type", "Flow", "Summary", "Slug")
SCOPE = r"[a-zA-Z0-9 ._/-]+"
SUMMARY = r"\S.*"
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
FLOWS = {"feat": "feature", "fix": "bugfix", "hotfix": "hotfix", "chore": "chore"}


def kit_file(name: str) -> str:
    return os.path.join(KIT, "templates", *name.split("/")) + ".md"


@functools.cache
def overrides() -> dict[str, list[str]]:
    with open(os.path.join(KIT, "templates", "variables.json"), encoding="utf-8") as handle:
        return dict(json.load(handle).get("overrides") or {})


def project_file(name: str) -> str:
    return os.path.join(root(), PROJECT, *name.split("/")) + ".md"


def template_file(name: str) -> str:
    found = project_file(name)
    return found if name in overrides() and os.path.isfile(found) else kit_file(name)


def read(name: str) -> str:
    with open(template_file(name), encoding="utf-8") as handle:
        text = handle.read()
    return text[:-1] if text.endswith("\n") else text


def names(text: str) -> list[str]:
    return VARIABLE.findall(text)


def parts(text: str) -> list[tuple[str, str]]:
    found, start = [], 0
    for match in VARIABLE.finditer(text):
        left, right = match.start(), match.end()
        while left > start and text[left - 1] in OPENERS:
            left -= 1
        while right < len(text) and text[right] in CLOSERS:
            right += 1
        if right < len(text) and text[right] in SEPARATORS:
            right += 1
        elif left > start and text[left - 1] in SEPARATORS:
            left -= 1
        found += [(text[start:left], ""), (text[left:right], match.group(1))]
        start = right
    found.append((text[start:], ""))
    return [part for part in found if part[0]]


def render_title(name: str, values: dict[str, str]) -> str:
    return "".join(piece if not variable else piece.replace("${%s}" % variable, values[variable])
                   for piece, variable in parts(read(name)) if not variable or values.get(variable)).strip()


def value_patterns(name: str, key: str = "") -> dict[str, str]:
    from manifest import setting
    from manifest_defaults import COMMITS

    if name == BRANCH_NAME:
        return {"Type": "|".join(map(re.escape, COMMITS)), "Flow": "|".join(FLOWS.values()), "Slug": SLUG,
                **({"IssueKey": key} if key else {})}
    if name == COMMIT_TITLE:
        import tracker

        return {"Type": "|".join(map(re.escape, COMMITS)), "Scope": SCOPE, "Breaking": "!", "Summary": SUMMARY,
                **({"IssueKey": issue} if (issue := tracker.active().key) else {})}
    return {"Type": "|".join(map(re.escape, COMMITS)), "Summary": SUMMARY,
            "Priority": "|".join(map(re.escape, setting("tracker", "priorities") or []))}


def branch_issue() -> str | None:
    import tracker
    from git_command import git_run

    done = git_run("symbolic-ref", "--short", "-q", "HEAD", check=False)
    branch = done.stdout.strip() if done.returncode == 0 else ""
    return (tracker.branch_issue(branch) or "") if branch else None


def template_pattern(name: str, values: dict[str, str], fixed: dict[str, str] | None = None) -> re.Pattern:
    fixed, pattern = fixed or {}, ""
    for piece, variable in parts(read(name)):
        if not variable:
            pattern += re.escape(piece)
            continue
        if variable in fixed and not fixed[variable] or variable not in values:
            continue
        before, _, after = piece.partition("${%s}" % variable)
        value = re.escape(fixed[variable]) if variable in fixed else f"(?:{values[variable]})"
        group = re.escape(before) + f"(?P<{variable}>{value})" + re.escape(after) if f"(?P<{variable}>" not in pattern \
            else re.escape(before) + f"(?P={variable})" + re.escape(after)
        pattern += group if variable in REQUIRED or variable in fixed else f"(?:{group})?"
    return re.compile(pattern)


def title_match(name: str, title: str, stored: bool = True) -> re.Match | None:
    fixed = {}
    if name == COMMIT_TITLE and not stored and (issue := branch_issue()) is not None:
        fixed["IssueKey"] = issue
    return template_pattern(name, value_patterns(name), fixed).fullmatch(title)
