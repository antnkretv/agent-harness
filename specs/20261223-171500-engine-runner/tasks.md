# Tasks: исполнитель движка 2.0

**Input**: [spec.md](spec.md), [plan.md](plan.md)

**Tests**: готовы в `tests/engine/` и `tests/workflows/`; новых нет, противоречивые ожидания правятся по ответу владельца.

## Phase 1: Журнал и определения

- [X] T001 ⭐ (M) Запись и чтение событий: конверт, маскирование, длинные тексты в `src/engine/journal/log.py`, `src/engine/api/journal.py` [FR-040]
- [X] T002 (S) Полный вывод команд: `src/core/api/process.py`, внес PR #287 [FR-040]
- [X] T003 ⭐ (M) Вычисление выражений в `src/engine/definition/values.py` [FR-001]
- [X] T004 (M) Файлы запуска из снимка в `src/engine/definition/snapshot.py` [FR-030]
- [X] T005 ⭐ (M) Свертка событий в `src/engine/run/state.py` [FR-007]

## Phase 2: US1 - шаги по порядку (P1)

- [X] T006 ⭐ (L) Места, шаги, переходы, пределы в `src/engine/run/walk.py` [FR-002]
- [X] T007 (M) Шаги `shell`, `gate`, `emit`, `wait` и действия модулей в `src/engine/run/steps.py` [FR-003]
- [X] T008 (S) Блокировка запуска в `src/engine/run/lock.py` [FR-008]
- [X] T009 (M) Команды `run`, `next`, `resume`, `skip`, `cancel`, `accept` в `src/engine/commands/` [FR-030]

## Phase 3: US2 - приемка отчета (P1)

- [X] T010 (S) Параметр `context` в `src/core/gates/gates.py`, внес PR #287 [FR-020]
- [X] T011 ⭐ (L) Отчет, гейты, `baseline`, требования, пределы в `src/engine/run/accept.py` [FR-020]
- [X] T012 (M) Контекст шага и текст задачи в `src/engine/context/`, `src/engine/prompts/` [FR-021]

## Phase 4: US3 - нужный запуск и флаги (P1)

- [X] T013 ⭐ (M) Выбор запуска в `src/engine/run/select.py`, рабочая копия в `src/engine/run/copy.py` [FR-030]
- [X] T014 ⭐ (L) Новые значения и возврат к шагу в `src/engine/run/service.py`, `src/engine/run/returns.py` [FR-033]
- [X] T015 (S) Запуск из кода модуля в `src/engine/api/workflows.py` [FR-010]

## Phase 5: US4 - команды журнала (P2)

- [X] T016 (M) Показ, архив и удаление в `src/engine/journal/{records,export,prune}.py` [FR-041]

## Phase 6: US5 - хуки (P2)

- [X] T017 (M) Состояние машины в `src/engine/journal/machine.py` [FR-051]
- [X] T018 (L) Правила в `src/engine/hooks/`, диспетчер и `src/engine/api/hooks.py` [FR-050]
- [X] T019 (S) Команда `src/modules/agents/commands/hook.py` [FR-050]

## Phase 7: Завершение

- [X] T020 (S) Ожидания тестов в `tests/engine/`: `test_config.py`, `test_journal.py`, `test_parallel.py`; `test_cli.py` и `test_engine.py` внес PR #287 [SC-001]
- [X] T021 (S) Документация: `docs/engine/README.md`, ADR 0003 и 0009, `system.md`, `functions-1x.md` [FR-030]
- [X] T022 (S) Проба `issue-dev` на заглушках и замер хука [SC-002]
- [X] T023 (S) Срок ожидания CI в `src/workflows/issue_dev/stages/ready/stage.yaml`, тип в `src/modules/cicd/types.py`, `ah call` в `src/core/commands/call.py` [FR-006]
- [X] T024 (M) Находки первого круга ревью: правила хуков workflow и этапа, `timeout` в `src/engine/run/limit.py`, `baseline`, секреты, чужой журнал [FR-021]
- [X] T025 (M) Находки второго круга ревью: флаги запуска одного места, запуск без файлов workflow в хуках, срок подписчика, маска до обработки текста [FR-034]
- [X] T026 (M) Находки третьего круга ревью: данные запуска одного места по их источнику, вложенные сроки, решение и его последствие одной группой записей [FR-034]
- [X] T027 (M) Находки четвертого круга ревью: срок на границе и уборка после него, значения кода пройденных шагов, привязка сессии, задача и прошлые данные запуска одного места [FR-034]
- [X] T028 (M) Находки пятого круга ревью: поиск запуска одного места по его файлам, тексты отказов, вызов и сообщение, пришедшие во время работы хука и запуска [FR-034]
- [X] T029 (M) Находки аудита владельца: запуск, оборванный на своей ветке, секрет во входе, контракт действий агента в движке, имена верхних слоев, печать только в командах, полный вывод гейта, параметр `diff`, предложения агента о требованиях [FR-034]
- [X] T030 (M) Находки независимого ревью правок аудита: рабочая копия до записи ветки, предложение из отклоненного отчета, задача без умолчаний входов, код отказа поиска, обязательное `paths` [FR-034]
