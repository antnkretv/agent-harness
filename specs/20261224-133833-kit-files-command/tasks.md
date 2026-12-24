# Tasks: Счетчик файлов поставки по модулям

**Input**: Design documents from `/specs/20261224-133833-kit-files-command/`

**Prerequisites**: plan.md, spec.md, research.md, quickstart.md

**Tests**: спека их не требует; команду проверяют по [quickstart.md](quickstart.md).

## Phase 1: Setup

Задач нет: инструменты комплекта уже настроены.

## Phase 2: Foundational

- [X] T001 Выделить из `stage` в `tools/kit_support/packaging.py` функцию `shipped_files(kit)`: таблица `files` архива вместе со страницами справки модуля `core`; `stage` берет таблицу из нее, архив не меняется [FR-004] (S)

## Phase 3: User Story 1 - Размер модулей комплекта (Priority: P1) 🎯 MVP

**Goal**: сопровождающий видит число файлов каждого модуля и общий итог.

**Independent Test**: сценарий [quickstart.md](quickstart.md).

- [X] T002 [US1] ⭐ Добавить подкоманду `files` в `tools/kit_support/cli.py` и ее тексты в `tools/messages.env`: строка на каждый путь каталога модулей, файл нескольких модулей учтен у каждого, последняя строка - число файлов без повторов [FR-001] [FR-002] [FR-003] [FR-005] [FR-006] (S)

## Phase 4: Polish

- [X] T003 Назвать `kit.py files` в `docs/maintainers/harness.md`: где видно число файлов модуля и как учтен файл нескольких модулей; флаги и назначение описывает `kit.py --help` [FR-001] [FR-003] (S)

## Dependencies & Execution Order

T001 => T002 => T003. Параллельных задач нет.

## Implementation Strategy

MVP - T001 и T002, T003 описывает готовую команду: одна история, одна поставка.
