# Implementation Plan: Отказ на несовместимых флагах проверки комплекта

**Branch**: `fix/kit-check-matrix-no-smoke` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/20261224-113652-kit-check-flag-conflict/spec.md`

## Summary

`check --no-smoke --matrix` отклоняется сразу после разбора аргументов: `main` проверяет пару флагов и зовет
ошибку парсера `check`. Она печатает usage и сообщение в stderr и завершает команду кодом 2.
Основание выбора - [research.md](research.md).

## Technical Context

### Инструменты комплекта (`tools/`)

**Language/Version**: Python; отдельного манифеста версии у `tools/` нет

**Primary Dependencies**: стандартная библиотека, `argparse`

**Storage**: нет

**Testing**: запуск по [quickstart.md](quickstart.md); новый тест не нужен: разбор флагов скрипта не входит в критерий `.agents/rules/ah-test-usefulness.md`

**Target Platform**: рабочая копия сопровождающего и CI

**Project Type**: CLI

**Затронутые модули / слои**: разбор аргументов в `tools/kit_support/cli.py`, реестр сообщений `tools/messages.env`

**Constraints**: `check --adapters --matrix` из `.github/workflows/check.yml` остается допустимым

**Scale/Scope**: одно условие и одно сообщение

## Constitution Check

- [x] **MVP и подтвержденная польза:** правка закрывает только ложный успех из постановки.
- [x] **Общие требования harness:** не нарушены, новый ADR не нужен.
- [x] **Принципы продукта:** дельта конституции применимых принципов не содержит.

После проектирования вывод тот же.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-113652-kit-check-flag-conflict/
├── spec.md
├── market.md
├── plan.md
├── research.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

Модели данных нет. Контракт команды задают FR-001 и FR-002, отдельного файла контракта нет.

### Source Code (repository root)

```text
tools/
├── kit_support/cli.py   # отказ на паре флагов
└── messages.env         # текст отказа
```

**Structure Decision**: правка остается в `tools/`; поставляемый комплект (`payload/`, `installer/`, `skills/`) не меняется.
