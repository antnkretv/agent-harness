# Tasks: Команда `modules` в `tools/kit.py`

**Input**: Design documents from `/specs/20261224-130310-kit-modules-command/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [quickstart.md](quickstart.md)

**Tests**: новых тестов нет: спека их не просит, основание - в разделе "Решения" плана.

Подготовительной и общей фаз нет: команда встает в готовый CLI.

## Phase 1: User Story 1 - Увидеть состав каталога модулей (Priority: P1) 🎯 MVP

**Goal**: одна команда печатает модули каталога и расширения под каждым.

**Independent Test**: шаги [quickstart.md](quickstart.md).

- [X] T001 [US1] ⭐ (S) Добавить описание команды `MSG_kit_cli_modules` в `tools/messages.env` [FR-004]
- [X] T002 [US1] ⭐ (S) Добавить в `tools/kit_support/cli.py` функцию вывода и подкоманду `modules`: идентификаторы модулей в порядке `order`, под каждым с отступом идентификаторы расширений; каталог дает `load_catalog` (после T001) [FR-001] [FR-002] [FR-003] [FR-005]

**Checkpoint**: вывод команды совпадает с каталогом.

## Dependencies & Execution Order

T001 => T002: справка подкоманды берет сообщение из реестра. Параллельных задач нет.

## Implementation Strategy

Обе задачи - один MVP и один PR.
