# Tasks: Самые долгие шаги smoke в выводе проверки

**Input**: Design documents from `/specs/20261224-154341-smoke-slowest-steps/`

**Prerequisites**: plan.md, spec.md, research.md, quickstart.md

**Tests**: новых тестов нет: спека их не просит, вывод скрипта проверяет сам запуск проверки.

## Phase 1: User Story 1 - Найти, что замедлило проверку (Priority: P1) 🎯 MVP

**Goal**: после итога smoke видны пять самых долгих шагов.

**Independent Test**: сценарии из [quickstart.md](quickstart.md).

- [X] T001 [US1] ⭐ (S) Записывать время каждого шага от конца предыдущего в `check`, через который шаг регистрирует и `expect`, в `tools/kit_support/smoke.py` [FR-005]
- [X] T002 [US1] ⭐ (S) Дать основному сценарию папку `main` в `tools/kit_support/smoke.py`, чтобы строка называла сценарий [FR-003]
- [X] T003 [US1] ⭐ (S) Печатать после итога до пяти самых долгих шагов в `tools/kit_support/smoke.py`, заголовок - в `tools/messages.env` [FR-001] [FR-002] [FR-004]

## Dependencies & Execution Order

T001 и T002, затем T003. Все задачи правят один файл, параллельных нет.

## Implementation Strategy

Одна история и есть MVP: задачи выходят одним PR.
