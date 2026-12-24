# Tasks: сводка находок по файлам в kit.py check

**Input**: Design documents from `specs/20261224-152110-check-findings-per-file/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [quickstart.md](quickstart.md)

**Tests**: спека тестов не требует, приемка - сценарии quickstart и финальные гейты.

## Phase 1: Setup

Подготовки и общих предпосылок нет.

## Phase 2: User Story 1 - Выбрать файл, с которого начать (Priority: P1) 🎯 MVP

**Goal**: под списком находок видно число находок в каждом файле по убыванию.

**Independent Test**: сценарии [quickstart.md](quickstart.md).

- [ ] T001 [US1] ⭐ (S) [FR-001] [FR-003] Добавить строку сводки и подпись "без файла" в tools/messages.env
- [ ] T002 [US1] ⭐ (S) [FR-001] [FR-002] [FR-003] [FR-004] [FR-005] [FR-006] Определить файл находки по началу текста и напечатать сводку между списком и общим числом в функции failed файла tools/kit_support/cli.py

**Checkpoint**: сумма чисел сводки равна общему числу находок, остальной вывод прежний.

## Dependencies & Execution Order

T001 => T002: код читает строки реестра. Параллельных задач нет.

## Implementation Strategy

Обе задачи - один MVP и один PR.
