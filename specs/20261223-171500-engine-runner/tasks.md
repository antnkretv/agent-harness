# Tasks: исполнитель движка 2.0

**Input**: [spec.md](spec.md), [plan.md](plan.md)

**Tests**: готовы в `tests/engine/` и `tests/workflows/`; новых нет, шесть ожиданий правятся по ответу владельца.

## Phase 1: Журнал и определения

- [ ] T001 ⭐ (M) Запись и чтение событий: конверт, маскирование, длинные тексты в `src/engine/journal/log.py`, `src/engine/api/journal.py` [FR-040]
- [ ] T002 (S) Полный вывод команд: `src/core/api/process.py`, `src/engine/journal/outputs.py` [FR-040]
- [ ] T003 ⭐ (M) Вычисление выражений в `src/engine/definition/values.py` [FR-001]
- [ ] T004 (M) Файлы запуска из снимка в `src/engine/definition/snapshot.py` [FR-030]
- [ ] T005 ⭐ (M) Свертка событий в `src/engine/run/state.py` [FR-007]

## Phase 2: US1 - шаги по порядку (P1)

- [ ] T006 ⭐ (L) Места, шаги, переходы, пределы в `src/engine/run/walk.py` [FR-002]
- [ ] T007 (M) Шаги `shell`, `gate`, `emit`, `wait` и действия модулей в `src/engine/run/steps.py` [FR-003]
- [ ] T008 (S) Блокировка запуска в `src/engine/run/lock.py` [FR-008]
- [ ] T009 (M) Команды `run`, `next`, `resume`, `skip`, `cancel`, `accept` в `src/engine/commands/` [FR-030]

## Phase 3: US2 - приемка отчета (P1)

- [ ] T010 (S) Параметр `context` в `src/core/gates/gates.py` [FR-020]
- [ ] T011 ⭐ (L) Отчет, гейты, `baseline`, требования, пределы в `src/engine/run/accept.py` [FR-020]
- [ ] T012 (M) Контекст шага и текст задачи в `src/engine/context/`, `src/engine/prompts/` [FR-021]

## Phase 4: US3 - нужный запуск и флаги (P1)

- [ ] T013 ⭐ (M) Выбор запуска в `src/engine/run/select.py`, рабочая копия в `src/engine/run/copy.py` [FR-030]
- [ ] T014 ⭐ (L) Новые значения и возврат к шагу в `src/engine/run/flags.py`, `src/engine/run/returns.py` [FR-033]
- [ ] T015 (S) Запуск из кода модуля в `src/engine/api/workflows.py` [FR-010]

## Phase 5: US4 - команды журнала (P2)

- [ ] T016 (M) Показ, архив и удаление в `src/engine/journal/{records,export,prune}.py` [FR-041]

## Phase 6: US5 - хуки (P2)

- [ ] T017 (M) Состояние машины в `src/engine/journal/machine.py` [FR-051]
- [ ] T018 (L) Правила в `src/engine/hooks/`, диспетчер и `src/engine/api/hooks.py` [FR-050]
- [ ] T019 (S) Команда `src/modules/agents/commands/hook.py` [FR-050]

## Phase 7: Завершение

- [ ] T020 (S) Шесть ожиданий тестов в `tests/engine/test_cli.py`, `tests/engine/test_engine.py` [SC-001]
- [ ] T021 (S) Документация: `docs/engine/README.md`, ADR 0003 и 0009, `system.md`, `functions-1x.md` [FR-030]
- [ ] T022 (S) Проба `issue-dev` на заглушках и замер хука [SC-002]
