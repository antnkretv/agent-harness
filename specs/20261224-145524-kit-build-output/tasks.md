# Tasks: Читаемый итог сборки комплекта

**Input**: Design documents from `/specs/20261224-145524-kit-build-output/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md)

## Phase 1: User Story 1 - Найти архив и его sha256 после сборки (Priority: P1)

**Goal**: папка сборки названа один раз, архив и sha256 стоят на своих строках

**Independent Test**: первые две команды из [quickstart.md](quickstart.md)

- [ ] T001 [US1] ⭐ (S) Заменить тексты итога сборки заголовком и подписанными строками в `tools/messages.env` [FR-001] [FR-002]
- [ ] T002 [US1] ⭐ (S) Печатать итог обычной сборки одной функцией с коротким путем папки в `tools/kit_support/packaging.py`; отказы не менять [FR-001] [FR-002] [FR-003] [FR-005] (после T001)

## Phase 2: User Story 2 - Собрать архив под решения проекта (Priority: P2)

**Goal**: режим `--config` выводит итог в том же виде

**Independent Test**: третья команда из [quickstart.md](quickstart.md)

- [ ] T003 [US2] (S) Перевести режим `--config` на ту же функцию в `tools/kit_support/packaging.py` и удалить неиспользуемые тексты из `tools/messages.env` [FR-004] (после T002)

## Порядок

Задачи идут подряд: они правят одни и те же два файла.
