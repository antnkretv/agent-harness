#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import script_paths  # noqa: E402,F401
from ci_common import (TASK_BASE, ROOT, block_lines, change_body, kit_owned,  # noqa: E402
                       shell_files, msg, release_change, gate_git, git)
from generated_sources import authored  # noqa: E402
from manifest import methodology, rule_setting, rules_by_id  # noqa: E402
from markdown_text import without_code  # noqa: E402

LARGEST = 5
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def numstat(fork: str, *target: str) -> list[tuple[str, int]]:
    parts = gate_git("diff", "--numstat", "-M", "-z", fork, *target, unread=msg("size_no_diff", fork)).split("\0")
    rows, index = [], 0
    while index < len(parts):
        head, index = parts[index], index + 1
        if not head:
            continue
        added, deleted, path = head.split("\t", 2)
        if not path:
            path, index = parts[index + 1], index + 2
        rows.append((path, sum(int(value) for value in (added, deleted) if value.isdigit())))
    return rows


def project_lines(fork: str, paths: list[str]) -> dict[str, int]:
    if not paths:
        return {}
    spans = {}
    for path in paths:
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                current = handle.read()
        except OSError:
            current = ""
        spans[path] = (block_lines(git("show", f"{fork}:{path}", check=False)), block_lines(current))
    counts = dict.fromkeys(paths, 0)
    path, left, right = "", 0, 0
    for line in gate_git("diff", "-U0", "--no-color", fork, "HEAD", "--", *paths,
                         unread=msg("size_no_diff", fork)).splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else path
        elif (found := HUNK.match(line)) is not None:
            left, right = int(found.group(1)), int(found.group(2))
        elif line.startswith("-") and not line.startswith("--- ") and path in spans:
            counts[path] += left not in spans[path][0]
            left += 1
        elif line.startswith("+") and path in spans:
            counts[path] += right not in spans[path][1]
            right += 1
    return counts


def reason(body: str, label: str) -> str:
    found = re.search(rf"^[ \t]*{re.escape(label)}[ \t]*(\S.*)$", without_code(body), re.M)
    return found.group(1).strip() if found else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("size_cli"))
    parser.add_argument("--base", default=TASK_BASE, help=msg("help_base"))
    parser.add_argument("--files", action="store_true", help=msg("size_cli_files"))
    args = parser.parse_args()
    if args.files:
        fork = gate_git("merge-base", args.base, "HEAD", unread=msg("size_no_diff", args.base)).strip()
        owned, exclude = kit_owned(shell_files()), rule_setting("pr-size", "exclude")
        print("\n".join(path for path, _ in numstat(fork) if authored(path, owned, exclude)))
        return 0

    branch = os.environ.get("PR_BRANCH", "").strip()
    if release_change(branch, args.base):
        print(msg("size_release", branch, args.base.removeprefix("origin/")))
        return 0
    files, lines, label = rule_setting("pr-size", "files"), rule_setting("pr-size", "lines"), methodology("tokens.sizeReason")
    fork = gate_git("merge-base", args.base, "HEAD", unread=msg("size_no_diff", args.base)).strip()
    entries = shell_files()
    blocks = {path for path, entry in entries.items() if entry.get("role") == "block"}
    rows = [row for row in numstat(fork, "HEAD") if authored(row[0], kit_owned(entries), rule_setting("pr-size", "exclude"))]
    project = project_lines(fork, [path for path, _ in rows if path in blocks])
    rows = [(path, project.get(path, count)) for path, count in rows if path not in project or project[path]]
    total = sum(count for _, count in rows)
    print(msg("size_counted", len(rows), total, files, lines))
    if len(rows) <= files and total <= lines:
        return 0
    given = reason(change_body(), label)
    if given:
        print(msg("size_reason", given))
        return 0
    print(msg("size_over", label, rules_by_id()["pr-size"]["doc"]))
    print(msg("size_largest", ", ".join(f"{path} ({count})" for path, count in
                                        sorted(rows, key=lambda row: -row[1])[:LARGEST])))
    return 1


if __name__ == "__main__":
    sys.exit(main())
