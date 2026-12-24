# Tasks: Отказ smoke-tools на неизвестном флаге

**Input**: Design documents from `/specs/20261224-102450-smoke-tools-unknown-flag/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [quickstart.md](quickstart.md)

**Tests**: автотестов нет, спека их не просит; приемка - команды из `quickstart.md`.

Фаз Setup и Foundational нет: готовить нечего.

## Phase 1: User Story 1 - Опечатка во флаге видна сразу (Priority: P1) 🎯 MVP

**Goal**: неверный вызов отказывает до установки и называет аргумент и допустимые значения.

**Independent Test**: раздел "Отказ" в `quickstart.md`.

- [X] T001 [US1] Разобрать аргументы до первой установки, отказать с кодом 2 на любом, кроме единственного `--github`, и выбирать вывод по запомненному режиму в `tools/smoke-tools.sh` (FR-001, FR-002, FR-003)

## Dependencies & Execution Order

Задача одна.

## Implementation Strategy

Одна история и есть MVP: правка в одном PR.
