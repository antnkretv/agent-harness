#!/usr/bin/env python3
"""Готовность без отчета аудита процесса.

Если задание аудита процесса упало, отчета нет, и проверка готовности называет недостающий аудит и путь к
отчету, а не сырую ошибку файловой системы.

    python3 .harness/tests/readiness-report.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".harness" / "kit" / "scripts"))
import script_paths  # noqa: E402,F401
import pipeline_readiness  # noqa: E402
from ci_common import forge, msg  # noqa: E402
from pipeline_state import Blocked  # noqa: E402

failed = 0
checked = 0


def report(name: str, want, got) -> None:
    global failed, checked
    checked += 1
    if want == got:
        return
    failed += 1
    print(f"  FAIL  {name}\n        ждали: {want}\n        было:  {got}", file=sys.stderr)


pipeline_readiness.review_verdict.trusted_publisher = lambda target: True
pipeline_readiness.review_evidence.policy_hash = lambda sha: "policy"
pipeline_readiness.review_evidence.task_hash = lambda number: "task"
forge.run_url = lambda: "https://ci.example.com/run/1"
change = SimpleNamespace(number=6, head_sha="a" * 40, base_sha="b" * 40)

print("readiness-report.py - готовность без отчета аудита:")
with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, "pipeline-audit.json")
    pipeline = SimpleNamespace(change=lambda: change, args=SimpleNamespace(report=path, publish_context=""))
    try:
        pipeline_readiness.Readiness(pipeline).check_ready()
        said = ""
    except Blocked as error:
        said = str(error)
    report("нет отчета - называет недостающий аудит и путь", (True, True, False),
           (msg("runtime_a_mandatory_process_audit_is_missing") in said, path in said, "Errno" in said))

print()
if failed:
    print(f"readiness-report: провалено {failed} из {checked}", file=sys.stderr)
    sys.exit(1)
print(f"readiness-report: {checked} проверок пройдено")
