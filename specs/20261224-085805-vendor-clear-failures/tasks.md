# Tasks: Понятные отказы команды vendor

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [quickstart.md](quickstart.md)

**Tests**: новых нет - основание в [plan.md](plan.md); приемка - прогон по `quickstart.md`.

Подготовительных задач нет: зависимости и структура прежние.

## Phase 1: Foundational

**Purpose**: порядок, при котором отказ не оставляет частичную поставку

- [X] T001 [FR-003] в `tools/kit_support/vendor.py` получать все первоисточники в подкаталоги одного временного каталога до первой записи поставки

## Phase 2: User Story 1 - Нет инструмента первоисточника (P1)

**Goal**: отказ называет `uvx` или `git` и репозиторий

**Independent Test**: сценарии "Нет `uvx`" и "Нет `git`" из `quickstart.md`

- [X] T002 [US1] [FR-001] проверить инструменты всех первоисточников до первого запуска в `tools/kit_support/vendor.py`, сообщение `kit_vendor_tool_missing` в `tools/messages.env`

## Phase 3: User Story 2 - Первоисточник не вернул HEAD (P1)

**Goal**: отказ называет репозиторий

**Independent Test**: сценарий "Нет `HEAD`" из `quickstart.md`

- [X] T003 [US2] [FR-002] отказать на пустом ответе `git ls-remote` в `tools/kit_support/vendor.py`, сообщение `kit_vendor_head_missing` в `tools/messages.env`

## Phase 4: Каталог поставки не найден

**Goal**: отказ вместо удаления поставленного каталога, которого нет у первоисточника

**Independent Test**: сценарий "Нет каталога поставки" из `quickstart.md`

- [X] T004 [FR-003] до записи сверить каталоги из `tools/vendor.json` с полученными в `tools/kit_support/vendor.py`, сообщение `kit_vendor_place_missing` в `tools/messages.env`

## Dependencies & Execution Order

T001, T002, T003, T004 по очереди: они правят один файл, параллельных задач нет. US1 и US2 друг от друга не зависят.

## Implementation Strategy

MVP - T001 и T002. T003 и T004 добавляют остальные отказы. Приемка - сценарии `quickstart.md`.
