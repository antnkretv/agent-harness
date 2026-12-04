#!/usr/bin/env python3
"""Отрицательные пробы методологии: гейт check-pipeline отказывает на каждом классе нарушения формы и смысла.

Каждая проба меняет одно место копии `.harness/kit/methodology.json` и зовет проверку контракта гейта
(`process_validation.check_contract`), которую check-pipeline.py запускает первой: форму по схеме, затем смысл
процессов - граф композиций, входные факты, реестр фактов, варианты шагов и их промпты, объезды и входы. Отказ
должен назвать место.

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
    del data["processes"]["develop"]["steps"][0]["executor"]
    return "processes.develop.steps[0].executor"


def bad_reference(data: dict) -> str:
    data["processes"]["develop"]["steps"][-1]["gates"] = ["no-such-rule"]
    return "no-such-rule"


def unknown_fact(data: dict) -> str:
    data["processes"]["develop"]["steps"][0]["done"].append("no-such-fact")
    return "no-such-fact"


def step(data: dict, process: str, name: str) -> dict:
    return next(item for item in data["processes"][process]["steps"] if item["id"] == name)


def need_unreached(data: dict) -> str:
    step(data, "develop", "claim")["needs"] = ["committed"]
    return "processes.develop.claim"


def dead_fact(data: dict) -> str:
    step(data, "merge", "after-merge")["done"] = ["workspace-retired"]
    return "issue-closed"


def variant_without_prompt(data: dict) -> str:
    del step(data, "develop", "sync-base")["prompts"]["merge"]
    return "processes.develop.sync-base"


def variant_unused(data: dict) -> str:
    step(data, "develop", "sync-base")["prompts"]["extra"] = step(data, "develop", "sync-base")["prompts"]["merge"]
    return "prompts.extra"


def value_uncovered(data: dict) -> str:
    step(data, "develop", "claim")["prompts"]["claim"] = step(data, "merge", "after-merge")["prompts"]["cleanup"]
    return "ChangeNumber"


def unknown_action(data: dict) -> str:
    step(data, "merge", "ready")["prompts"]["local"]["action"] = "no-such-action"
    return "no-such-action"


def transition_target(data: dict) -> str:
    step(data, "review", "review")["transitions"]["changes"]["target"] = "no-such-stage"
    return "pipelines.change.review"


def detour_unknown(data: dict) -> str:
    step(data, "release-merge", "ready")["prompts"]["fix"]["detour"]["pipeline"] = "no-such-pipeline"
    return "no-such-pipeline"


def pipeline_unreachable(data: dict) -> str:
    data["pipelines"]["orphan"] = ["review"]
    return "pipelines.orphan"


def entry_stop(data: dict) -> str:
    data["entries"]["ah-issue-dev"]["until"] = ["no-such-stop"]
    return "no-such-stop"


def prompt_unreferenced(data: dict) -> str:
    del step(data, "develop", "claim")["prompts"]["claim"]
    step(data, "develop", "claim")["prompts"]["claim"] = data["session"]["watch"]
    return "prompts/steps/develop/claim/claim.md"


def audit_composition(data: dict) -> str:
    step(data, "verification", "test-audit")["executor"] = "human"
    return "entries.issue-agent"


def second_default(data: dict) -> str:
    data["entries"]["ah-release"]["default"] = True
    return "ah-issue-dev, ah-release"


PROBES = {"неизвестный ключ": unknown_key, "неверный тип": wrong_type, "пропуск обязательного": missing_required,
          "гейт не называет правило": bad_reference, "факт вне реестра": unknown_fact,
          "входной факт раньше не производится": need_unreached, "мертвый факт реестра": dead_fact,
          "вариант без промпта": variant_without_prompt, "лишний вариант": variant_unused,
          "значение промпта не дает вариант": value_uncovered, "действие вне реестра": unknown_action,
          "переход в пустоту": transition_target, "объезд в неизвестный конвейер": detour_unknown,
          "конвейер вне входов": pipeline_unreachable, "остановка входа вне конвейера": entry_stop,
          "промпт без ссылки": prompt_unreferenced, "состав аудита CI у входа agent": audit_composition,
          "два входа по умолчанию": second_default}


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
