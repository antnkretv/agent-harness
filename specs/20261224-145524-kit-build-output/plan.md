# Implementation Plan: Читаемый итог сборки комплекта

**Branch**: `feat/kit-build-output` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/20261224-145524-kit-build-output/spec.md`

## Summary

`kit.py build` печатает заголовок с папкой сборки и под ним подписанные строки: архив, sha256, каталог, скрипты
установки. Оба режима печатают итог одной функцией, тексты лежат в реестре `tools/messages.env`.

## Technical Context

**Language/Version**: Python, только стандартная библиотека

**Primary Dependencies**: нет

**Storage**: нет

**Testing**: `kit.py check --adapters` и запуск сборки по [quickstart.md](quickstart.md). Новый тест не нужен:
логики, кроме выбора вида пути, нет

**Target Platform**: Linux, macOS, Windows

**Project Type**: CLI сопровождения комплекта

**Затронутые модули / слои**: `tools/kit_support/packaging.py`, `tools/messages.env`

**Constraints**: состав и содержимое архива не меняются; тексты - только в реестре сообщений

**Scale/Scope**: одна команда, два режима

Открытых технических вопросов, сущностей данных и внешних контрактов нет, поэтому `research.md`, `data-model.md` и
`contracts/` не заводятся.

## Constitution Check

- [x] **MVP и подтвержденная польза:** меняется только итог `build`, без флагов, цвета и JSON.
- [x] **Общие требования harness:** не нарушены; ADR не нужен.
- [x] **Принципы продукта:** в дельте конституции их нет.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-145524-kit-build-output/
├── spec.md
├── market.md
├── plan.md
├── quickstart.md
├── tasks.md
└── checklists/requirements.md
```

### Source Code (repository root)

```text
tools/
├── kit_support/packaging.py   # печать итога сборки
└── messages.env               # тексты итога
```

**Structure Decision**: функция печати итога живет рядом с `build` в `packaging.py`. Папка сборки внутри текущего
каталога выводится относительным путем; вне его или при совпадении с ним - полным.
