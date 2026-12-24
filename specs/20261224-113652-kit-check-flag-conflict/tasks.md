# Tasks: Отказ на несовместимых флагах проверки комплекта

**Input**: Design documents from `specs/20261224-113652-kit-check-flag-conflict/`

**Prerequisites**: plan.md, spec.md, research.md, quickstart.md

Подготовительных и общих задач нет: правка целиком относится к User Story 1.

## Phase 1: User Story 1 - Отказ вместо ложного успеха (Priority: P1) 🎯 MVP

**Goal**: `check` не завершается успехом, если запрошенная матрица не запускалась.

**Independent Test**: команды из [quickstart.md](quickstart.md).

- [X] T001 [US1] ⭐ (S) Добавить в tools/messages.env текст отказа, который называет `--matrix` и `--no-smoke` [FR-001]
- [X] T002 [US1] ⭐ (S) В tools/kit_support/cli.py после разбора аргументов отклонять пару `--no-smoke` и `--matrix` ошибкой парсера `check`, не меняя допустимость `--adapters --matrix` [FR-001] [FR-002]

## Dependencies & Execution Order

T002 использует сообщение из T001. Параллельных задач нет.
