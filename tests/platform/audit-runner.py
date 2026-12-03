#!/usr/bin/env python3
"""Исполнитель аудита процесса в отчете CI против методологии: свое поле процесса, иначе верхний `auditRunner`.

Отчет аудита (`pipeline-audit.json`) называет исполнителя каждого процесса. Проверка Ready сверяет его с
методологией базы PR, а публикация `pipeline/ready` - с методологией головы. Сверка с пустым полем процесса
отклоняла бы каждый отчет, а сверка с методологией не той ветки пропускала бы аудит исполнителем, которого
доверенная политика не называет.

    python3 .harness/tests/audit-runner.py
"""

from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT / ".harness" / "kit").is_dir():
    ROOT = ROOT.parent
if not (ROOT / ".harness" / "kit" / "methodology.json").is_file():
    raise SystemExit(f"Installed harness file is missing: {ROOT / '.harness' / 'kit' / 'methodology.json'}")
os.chdir(ROOT)
runpy.run_path(str(ROOT / ".harness" / "kit" / "scripts" / "script_paths.py"))
from manifest import methodology  # noqa: E402
import pipeline_readiness  # noqa: E402
import pipeline_state  # noqa: E402


def main() -> int:
    print("audit-runner.py - исполнитель аудита процесса против методологии:")
    current = methodology("auditRunner")
    other = current + "-base"
    plain, own = {"steps": []}, {"steps": [], "auditRunner": "own-runner"}
    base = {"pipelines": {"change": ["develop"]}, "processes": {"develop": {"doc": "d.md", "steps": []}},
            "runner": "base-agent", "auditRunner": other}
    original = pipeline_state.base_manifest
    pipeline_state.base_manifest = lambda sha, name: base
    try:
        composition, processes, runners = pipeline_state.base_definitions("0" * 40, "change")
    finally:
        pipeline_state.base_manifest = original
    rows = [
        ("процесс без своего поля принимает верхний исполнитель головы", {"develop": {"runner": current}}, {"develop": plain}, None, ""),
        ("процесс без своего поля отклоняет чужого исполнителя", {"develop": {"runner": "x"}}, {"develop": plain}, None, "develop"),
        ("свое поле процесса важнее верхнего", {"develop": {"runner": "own-runner"}}, {"develop": own}, None, ""),
        ("верхний исполнитель при своем поле отклонен", {"develop": {"runner": current}}, {"develop": own}, None, "develop"),
        ("базовая методология отдает верхний исполнитель", {"develop": {"runner": other}}, processes, runners, ""),
        ("исполнитель головы против базы отклонен", {"develop": {"runner": current}}, processes, runners, "develop"),
        ("процесс вне методологии отклонен", {"verification": {"runner": current}}, {"develop": plain}, None, "verification"),
    ]
    failed = 0
    for name, audits, declared, top, want in rows:
        got = pipeline_readiness.foreign_runner(audits, declared, top)
        passed = got == want
        failed += not passed
        print(f"  {'ok  ' if passed else 'FAIL'}  {name}")
        if not passed:
            print(f"        ждали {want!r}, получили {got!r}", file=sys.stderr)
    shaped = composition == ["develop"] and runners == {"runner": "base-agent", "auditRunner": other}
    failed += not shaped
    print(f"  {'ok  ' if shaped else 'FAIL'}  base_definitions отдает композицию и верхних исполнителей базы")
    print()
    if failed:
        print(f"audit-runner: проверок не прошло {failed}", file=sys.stderr)
        return 1
    print(f"audit-runner: проверок пройдено {len(rows) + 1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
