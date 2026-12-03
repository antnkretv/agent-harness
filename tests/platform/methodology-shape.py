#!/usr/bin/env python3
"""Отрицательные пробы схемы методологии: гейт check-pipeline отказывает на каждом классе нарушения формы.

Каждая проба меняет одно место копии `.harness/kit/methodology.json` и зовет проверку контракта гейта
(`process_validation.check_contract`), которую check-pipeline.py запускает первой. Отказ должен назвать место.

    python3 .harness/tests/methodology-shape.py
"""

from __future__ import annotations

import copy
import json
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
SOURCE = ROOT / ".harness" / "kit" / "methodology.json"
if not SOURCE.is_file():
    raise SystemExit(f"Installed harness file is missing: {SOURCE}")
os.chdir(ROOT)
runpy.run_path(str(ROOT / ".harness" / "kit" / "scripts" / "script_paths.py"))
import process_validation  # noqa: E402

BASE = json.loads(SOURCE.read_text(encoding="utf-8"))


def unknown_key(data: dict) -> str:
    data["review"]["labels"]["extra"] = "x"
    return "review.labels.extra"


def wrong_type(data: dict) -> str:
    data["review"]["limits"]["stallRounds"] = "4"
    return "review.limits.stallRounds"


def missing_required(data: dict) -> str:
    del data["processes"]["develop"]["steps"][0]["actor"]
    return "processes.develop.steps[0].actor"


def bad_reference(data: dict) -> str:
    data["processes"]["develop"]["steps"][-1]["gates"] = ["no-such-rule"]
    return "no-such-rule"


def unknown_fact(data: dict) -> str:
    data["processes"]["develop"]["steps"][0]["produces"].append("no-such-fact")
    return "no-such-fact"


PROBES = {"неизвестный ключ": unknown_key, "неверный тип": wrong_type, "пропуск обязательного": missing_required,
          "гейт не называет правило": bad_reference, "факт вне реестра": unknown_fact}


def contract(data: dict) -> list[str]:
    original = process_validation.load_methodology
    process_validation.load_methodology = lambda: data
    try:
        problems: list[str] = []
        process_validation.check_contract(problems)
        return problems
    finally:
        process_validation.load_methodology = original


def main() -> int:
    print("methodology-shape.py - отказы схемы методологии:")
    failed = 0
    clean = contract(copy.deepcopy(BASE))
    print(f"  {'ok  ' if not clean else 'FAIL'}  исходная методология принята")
    failed += bool(clean)
    for name, probe in PROBES.items():
        data = copy.deepcopy(BASE)
        place = probe(data)
        found = contract(data)
        passed = any(place in line for line in found)
        failed += not passed
        print(f"  {'ok  ' if passed else 'FAIL'}  {name}: {place}")
        if not passed:
            print("        отказ: " + ("; ".join(found) or "нет"), file=sys.stderr)
    print()
    if failed:
        print(f"methodology-shape: проб не прошло {failed}", file=sys.stderr)
        return 1
    print(f"methodology-shape: проб пройдено {len(PROBES) + 1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
