from __future__ import annotations

from functools import cache
import re


def glob_pattern(pattern: str) -> str:
    found, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            found, index = found + "(?:.*/)?", index + 3
        elif pattern.startswith("**", index):
            found, index = found + ".*", index + 2
        elif pattern[index] == "*":
            found, index = found + "[^/]*", index + 1
        elif pattern[index] == "?":
            found, index = found + "[^/]", index + 1
        elif pattern[index] == "{" and "}" in pattern[index:]:
            end = pattern.index("}", index)
            found += "(?:" + "|".join(glob_pattern(part) for part in pattern[index + 1:end].split(",")) + ")"
            index = end + 1
        else:
            found, index = found + re.escape(pattern[index]), index + 1
    return found


@cache
def compiled(pattern: str) -> tuple[re.Pattern, bool]:
    pattern = pattern.strip().removeprefix("./")
    if pattern.endswith("/"):
        pattern += "**"
    return re.compile(glob_pattern(pattern)), "/" not in pattern


def glob_matches(pattern: str, path: str) -> bool:
    expression, bare = compiled(pattern)
    return bool(expression.fullmatch(path) or (bare and expression.fullmatch(path.rsplit("/", 1)[-1])))
