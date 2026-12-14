"""Бюджет тестов комплекта: новые сценарии самопроверок и smoke в рабочем дереве против точки ветвления от базы.

Сценарий узнается по имени: шаг smoke, функция check_*, строка report(...) и eq в самопроверках.
Переименование считается новым сценарием. С описанием PR каждый новый сценарий должен быть в нем назван:
правило ah-test-usefulness требует строку PR на сценарий.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path

from .context import KIT, msg

PATHS = ("tools/kit_support/smoke.py", "tests/platform")
NAMES = (re.compile(r"""self\.(?:check|expect|answered|configure)\(\s*(?:step\(\s*)?["']([^"']+)["']"""),
         re.compile(r"""\breport\(\s*["']([^"']+)["']"""),
         re.compile(r"^\s*def (check_\w+)\("),
         re.compile(r"""^\s*eq\s+["']([^"']+)["']"""))


def named(lines: list[str]) -> Counter:
    return Counter(found.group(1) for line in lines for pattern in NAMES if (found := pattern.search(line)))


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=KIT, capture_output=True, text=True, encoding="utf-8", check=False)


def added(base: str) -> list[str]:
    diff = git("diff", "--unified=0", "--no-color", "--merge-base", base, "--", *PATHS).stdout
    lines = [line for line in diff.splitlines() if not line.startswith(("+++", "---"))]
    gained = named([line[1:] for line in lines if line.startswith("+")])
    for path in git("ls-files", "--others", "--exclude-standard", "--", *PATHS).stdout.split():
        gained += named((KIT / path).read_text(encoding="utf-8").splitlines())
    lost = named([line[1:] for line in lines if line.startswith("-")])
    return sorted((gained - lost).elements())


def budget(args: argparse.Namespace) -> int:
    if git("rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}").returncode:
        print(msg("kit_budget_no_base", args.base))
        return 1
    fresh = added(args.base)
    if not fresh:
        print(msg("kit_budget_none", args.base))
        return 0
    print(msg("kit_budget_count", args.base, len(fresh)))
    for name in fresh:
        print(f"  {name}")
    if not args.body:
        return 0
    body = Path(args.body).read_text(encoding="utf-8")
    unnamed = [name for name in fresh if name not in body]
    if unnamed:
        print(msg("kit_budget_unnamed", ", ".join(unnamed)))
        return 1
    return 0
