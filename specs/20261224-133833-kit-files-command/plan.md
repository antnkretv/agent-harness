# Implementation Plan: Счетчик файлов поставки по модулям

**Branch**: `feat/kit-files-command` | **Date**: 2026-12-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/20261224-133833-kit-files-command/spec.md`

## Summary

Подкоманда `kit.py files` считает файлы таблицы `files` манифеста архива по модулям и печатает строку на
модуль и общий итог. Таблицу, которую сейчас дополняет страницами справки только сборка `stage`, отдает
общая функция: числа команды и состав архива не расходятся.

## Technical Context

### Профиль: инструменты комплекта (`tools/`)

Приложений в `apps[]` манифеста нет: правка целиком в инструментах репозитория-источника.

**Language/Version**: Python; минимальная версия - запись `python` в `installer/kit.json`

**Primary Dependencies**: стандартная библиотека

**Storage**: нет

**Testing**: `tools/kit.py check --adapters`; новых тестов нет ([критерий полезности](../../.agents/rules/ah-test-usefulness.md))

**Target Platform**: рабочая копия репозитория комплекта

**Project Type**: CLI

**Затронутые модули / слои**: `tools/kit_support/`, `tools/messages.env`, `docs/maintainers/harness.md`

**Constraints**: код без комментариев, тексты - в `tools/messages.env`, файлы репозитория команда не меняет

**Scale/Scope**: одна подкоманда, 460 файлов, 31 модуль

## Constitution Check

- [x] **MVP и подтвержденная польза:** только заказанная команда, без флагов, фильтров и машинного формата.
- [x] **Общие требования harness:** состав архива и принадлежность модулю берутся из действующих функций; порог нового ADR не пройден.
- [x] **Принципы продукта:** в дельте конституции их нет.

После проектирования проверка повторена, результат тот же.

## Project Structure

### Documentation (this feature)

```text
specs/20261224-133833-kit-files-command/
├── spec.md
├── market.md
├── plan.md
├── research.md
├── quickstart.md
├── tasks.md
└── checklists/requirements.md
```

`data-model.md` и `contracts/` не нужны: команда ничего не хранит, внешнего интерфейса у нее нет.

### Source Code (repository root)

```text
tools/
├── messages.env             # описание команды, строка модуля и строка итога
└── kit_support/
    ├── packaging.py         # shipped_files: таблица файлов архива; ее же берет stage
    └── cli.py               # подкоманда files

docs/maintainers/harness.md  # как команда считает файл нескольких модулей
```

**Structure Decision**: таблица файлов живет в `packaging.py` рядом со сборкой, подсчет и вывод - в `cli.py` рядом с `check`.
