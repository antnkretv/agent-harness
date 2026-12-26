"""Names by templates of the settings: commit titles and branches."""

import re
from collections.abc import Mapping
from typing import Any

from core.api import config

from ..messages import msg
from ..types import ParseRefOut

_VARIABLE = re.compile(r"\$\{(\w+)\}")
_OPENERS, _CLOSERS, _SEPARATORS = "([{", ")]}", " -_/"
_REQUIRED = ("Type", "Flow", "Summary", "Slug", "Version", "Tag")
_VERSION = r"\d+\.\d+\.\d+(?:-rc\.\d+)?"
_PATTERNS = {
    "Type": r"[\w-]+", "Flow": r"[\w-]+", "Scope": r"[^()\[\]{}]+", "Breaking": "!", "Summary": r"\S.*",
    "IssueKey": r"#?\d+|[A-Z][A-Z0-9_]*-\d+", "IssueKeyLower": r"\d+|[a-z][a-z0-9_]*-\d+",
    "Slug": r"[a-z0-9]+(?:-[a-z0-9]+)*", "Version": _VERSION, "Tag": f"v{_VERSION}",
}
_LISTS = {"Type": "commit-types", "Flow": "branch-flows"}
_BRANCHES = ("release-branch", "hotfix-branch", "back-merge-branch", "branch-name")   # release есть и среди flow
_FIELDS = {"Type": "type", "Flow": "flow", "Scope": "scope", "Summary": "summary", "Slug": "summary", "IssueKey": "key",
           "IssueKeyLower": "key", "Version": "version", "Tag": "tag"}

_SLUG_LIMIT = 64
# Кириллица от а до я, за ней ё.
_LATIN = dict(zip(map(chr, (*range(0x430, 0x450), 0x451)),
                  ("a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f",
                   "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya", "e"), strict=True))


def settings() -> Mapping[str, Any]:
    """Returns the settings of the module."""
    return config.settings("git")


def render(template: str, values: Mapping[str, str]) -> str:
    """Returns a name by the template of a setting."""
    pieces = _pieces(settings()[template])
    text = "".join(piece.replace(f"${{{name}}}", values[name]) if name else piece
                   for piece, name in pieces if not name or values.get(name)).strip()
    last = pieces[-1][1]
    # Разделитель перед последней переменной лежит в куске предыдущей.
    return text.rstrip(_SEPARATORS) if last and not values.get(last) else text


def parse(kind: str, text: str) -> ParseRefOut:
    """Parses a commit title or a branch name."""
    templates = ("commit-title",) if kind == "commit-title" else _BRANCHES
    for template in templates:
        found = _match(template, text)
        if found:
            fields: dict[str, Any] = {_FIELDS[name]: value for name, value in found.items() if name in _FIELDS}
            if "key" in fields:
                fields["key"] = fields["key"].upper()
            if "Breaking" in found:
                fields["breaking"] = True
            return {"valid": True, "template": template, **fields}  # type: ignore[return-value]
    return {"valid": False, "errors": _errors(templates[-1], text)}


def slug(text: str) -> str:
    """Returns the words of a text in Latin letters joined by hyphens."""
    found = ""
    for word in re.findall(r"[a-z0-9]+", "".join(_LATIN.get(letter, letter) for letter in text.lower())):
        longer = f"{found}-{word}" if found else word
        if len(longer) > _SLUG_LIMIT:
            break
        found = longer
    return found


def _pieces(template: str) -> list[tuple[str, str]]:
    """Splits a template into texts and variables with the brackets and the separator that leave with an empty value."""
    found, start = [], 0
    for match in _VARIABLE.finditer(template):
        left, right = match.span()
        while left > start and template[left - 1] in _OPENERS:
            left -= 1
        while right < len(template) and template[right] in _CLOSERS:
            right += 1
        if right < len(template) and template[right] in _SEPARATORS:
            right += 1
        elif left > start and template[left - 1] in _SEPARATORS:
            left -= 1
        found += [(template[start:left], ""), (template[left:right], match[1])]
        start = right
    return [piece for piece in (*found, (template[start:], "")) if piece[0]]


def _match(template: str, text: str, listed: bool = True) -> dict[str, str] | None:
    """Returns the variables of a name, without the lists of types and flows if listed is off."""
    values, pattern = settings(), ""
    for piece, name in _pieces(values[template]):
        if not name:
            pattern += re.escape(piece)
            continue
        before, _, after = piece.partition(f"${{{name}}}")
        value = "|".join(map(re.escape, values[_LISTS[name]])) if listed and name in _LISTS else _PATTERNS.get(name, ".+")
        group = f"{re.escape(before)}(?P<{name}>{value}){re.escape(after)}"
        pattern += group if name in _REQUIRED else f"(?:{group})?"
    found = re.fullmatch(pattern, text)
    return {name: value for name, value in found.groupdict().items() if value} if found else None


def _errors(template: str, text: str) -> list[str]:
    values, loose = settings(), _match(template, text, listed=False) or {}
    wrong = [msg("name_not_listed", loose[name], setting, ", ".join(values[setting]))
             for name, setting in _LISTS.items() if name in loose and loose[name] not in values[setting]]
    return wrong or [msg("name_no_match", text, values[template])]
