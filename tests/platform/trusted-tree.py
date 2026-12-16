#!/usr/bin/env python3
"""Отдельное дерево задания с доверенным комплектом остается чистым.

Аудит круга, агент задач и выпуск работают в отдельном клоне головы и кладут туда комплект и ссылки агентов из
установки. Аудит требует закоммиченное чистое дерево, поэтому положенное комплектом git не видит.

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
from ci_common import installed_record, place_trusted  # noqa: E402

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
    for _ in range(2):
        place_trusted(tree)
    report("комплект и ссылки положены", True, bool(installed_record().get("links")) and (Path(tree) / ".harness" / "kit").is_dir())
    report("после доверенного комплекта дерево чистое", "", git(tree, "status", "--porcelain"))
    exclude = Path(tree, ".git", "info", "exclude").read_text(encoding="utf-8").splitlines()
    report("повтор не дублирует исключения", len(exclude), len(set(exclude)))

print()
if failed:
    print(f"trusted-tree: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"trusted-tree: {checked} проверок пройдено")
