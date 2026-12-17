#!/usr/bin/env python3
"""Отдельное дерево задания с доверенным комплектом остается чистым.

Аудит круга и агент задач работают в отдельном клоне головы, выпуск - в рабочей копии, и кладут туда комплект и
ссылки агентов из установки. Аудит требует закоммиченное чистое дерево, поэтому положенное комплектом git не видит.

    python3 .harness/tests/trusted-tree.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
import script_paths  # noqa: E402,F401
from ci_common import place_trusted  # noqa: E402

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


def git(tree: str, *args: str) -> str:
    return subprocess.run(["git", "-C", tree, *args], capture_output=True, text=True, encoding="utf-8", check=True).stdout


print("trusted-tree.py - дерево с доверенным комплектом:")
with tempfile.TemporaryDirectory() as folder:
    tree = os.path.join(folder, "head")
    subprocess.run(["git", "clone", "-q", "--no-local", str(ROOT), tree], check=True)
    git(tree, "checkout", "-q", "--detach")
    report("клон головы чистый", "", git(tree, "status", "--porcelain"))
    place_trusted(tree)
    exclude = Path(tree, ".git", "info", "exclude")
    first = exclude.read_text(encoding="utf-8")
    report("комплект кладет то, что скрывают только исключения дерева", True,
           bool(git(tree, "ls-files", "--others", "--exclude-per-directory=.gitignore")))
    report("после доверенного комплекта дерево чистое", "", git(tree, "status", "--porcelain"))
    place_trusted(tree)
    report("повтор не меняет исключения", first, exclude.read_text(encoding="utf-8"))

    copy = os.path.join(folder, "copy")
    git(tree, "worktree", "add", "-q", "--detach", copy)
    place_trusted(copy)
    key = git(copy, "rev-parse", "--absolute-git-dir").strip()
    shared = exclude.read_text(encoding="utf-8")
    report("рабочая копия чистая, исключения - разделом ее каталога git", ("", True, True),
           (git(copy, "status", "--porcelain"), shared.startswith(first),
            f"# harness:begin {key}\n" in shared and shared.rstrip().endswith(f"# harness:end {key}")))

print()
if failed:
    print(f"trusted-tree: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"trusted-tree: {checked} проверок пройдено")
