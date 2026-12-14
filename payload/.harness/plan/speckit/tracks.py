#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "..", "scripts", "check"), os.path.join(HERE, "..", "..", "scripts")]
import script_paths  # noqa: E402,F401
from ci_common import ROOT, msg, reported  # noqa: E402
from docs_checks import readable, report, skill_path, tracked  # noqa: E402

NUMBERS = {"timestamp": r"\d{8}-\d{6}", "sequential": r"\d{3,}"}
SCANNED = (".md", ".py", ".sh", ".json", ".yml", ".yaml", ".cs", ".ts", ".tsx", ".js", ".mjs", ".txt")
FORMATS = (".md", ".txt", ".json")


def track_link() -> re.Pattern:
    try:
        with open(os.path.join(ROOT, ".specify", "init-options.json"), encoding="utf-8-sig") as handle:
            numbering = json.load(handle).get("feature_numbering", "sequential")
    except (OSError, ValueError):
        numbering = "sequential"
    number = NUMBERS.get(numbering) or "|".join(NUMBERS.values())
    return re.compile(rf"(?:(?<![\w./-])|(?<=\.\./))specs/((?:{number})-[a-z0-9-]+)")


def retired(files: list[str]) -> list[str]:
    if not os.path.isdir(os.path.join(ROOT, "specs")):
        return []
    pattern, problems = track_link(), []
    for path in files:
        if skill_path(path) or not path.endswith(SCANNED):
            continue
        try:
            text = readable(path)
        except (UnicodeDecodeError, OSError):
            continue
        seen: dict[str, int] = {}
        for match in pattern.finditer(text):
            seen.setdefault(match.group(1), text[: match.start()].count("\n") + 1)
        problems += [f"{path}:{line} => specs/{slug}" for slug, line in seen.items()
                     if not os.path.isdir(os.path.join(ROOT, "specs", slug))]
    return problems


def main() -> int:
    every = tracked()
    found = report(msg("tracks_title_retired"), retired(every), msg("tracks_hint_retired"))
    found += report(msg("tracks_title_formats"), [path for path in every if path.startswith("specs/") and not path.endswith(FORMATS)],
                    msg("tracks_hint_formats"))
    return reported(found)


if __name__ == "__main__":
    sys.exit(main())
