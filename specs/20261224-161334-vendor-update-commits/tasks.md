# Tasks: Прежний и новый коммит в выводе vendor --update

**Input**: Design documents from `/specs/20261224-161334-vendor-update-commits/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [quickstart.md](quickstart.md)

## Phase 1: User Story 1 - Сопровождающий видит, сдвинулся ли первоисточник (Priority: P1) 🎯 MVP

**Goal**: строка первоисточника говорит, изменился ли закрепленный коммит.

**Independent Test**: четыре состояния из [quickstart.md](quickstart.md).

- [ ] T001 [US1] ⭐ (S) Добавить в `tools/messages.env` сообщения о сдвиге коммита, прежнем коммите и первом закреплении, каждое с числом мест [FR-001] [FR-002] [FR-004]
- [ ] T002 [US1] ⭐ (S) В `tools/kit_support/vendor.py` запомнить закрепленный коммит до замены и выбрать сообщение по паре коммитов; без `--update` оставить нынешнее [FR-001] [FR-002] [FR-003] [FR-004]

## Dependencies & Execution Order

T002 использует сообщения из T001. Параллельных задач нет.
