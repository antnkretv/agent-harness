# Implementation Plan: Отказ smoke-tools на неизвестном флаге

**Branch**: `fix/smoke-tools-unknown-flag` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/20261224-102450-smoke-tools-unknown-flag/spec.md`

## Summary

`tools/smoke-tools.sh` разбирает аргументы до первой установки. Верный `--github` он запоминает и
сдвигает, а на любом оставшемся аргументе пишет сообщение в stderr и завершается с кодом 2. Конец скрипта
выбирает вывод по запомненному режиму, а не по `$1`.

## Technical Context

### Инструменты сопровождения (`tools/`)

**Language/Version**: Bash

**Primary Dependencies**: новых нет

**Storage**: нет

**Testing**: ручная проверка по [quickstart.md](quickstart.md); перед мержем - `kit.py check --adapters`

**Target Platform**: раннер CI и удаленная сессия Claude Code

**Project Type**: служебный скрипт, в архив поставки не входит

**Затронутые модули / слои**: `tools/smoke-tools.sh`

**Constraints**: вызовы без аргументов и с `--github` не меняются

**Scale/Scope**: один файл

## Constitution Check

- [x] **MVP и подтвержденная польза:** только заказанный отказ, без `--help` и новых флагов.
- [x] **Общие требования harness:** нарушений нет, ADR не нужен: граница и решение не меняются.
- [x] **Принципы продукта:** в дельте конституции их нет.

После проектирования вывод тот же.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-102450-smoke-tools-unknown-flag/
├── spec.md
├── market.md
├── plan.md
├── research.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

`data-model.md` и `contracts/` не нужны: данных нет, контракт вызова целиком в спеке.

### Source Code (repository root)

```text
tools/
└── smoke-tools.sh   # разбор аргументов до установки
```

**Structure Decision**: меняется только `tools/smoke-tools.sh`. Вызовы в `.github/workflows/check.yml`,
`.github/workflows/release.yml`, `.claude/hooks/session-start.sh` и `docs/maintainers/README.md` верны и
остаются как есть. Автотест не добавляется: критерий полезности запрещает тест скрипта.
