# Tasks: ядро 2.0 без движка

**Input**: [spec.md](spec.md), [plan.md](plan.md)

**Tests**: красные тесты уже в `tests/core/`, задач на тесты нет.

## Phase 1: Основа

- [ ] T001 ⭐ (M) [P] Вендоренный PyYAML с заглушками типов и обертка YAML 1.2 с правкой текста в `src/core/lib/vendor/yaml/`, `src/core/lib/yaml.py` [FR-006] [FR-009]
- [ ] T002 ⭐ (M) [P] Валидатор схем в `src/core/lib/json_schema.py` [FR-002] [FR-007] [FR-010]
- [ ] T003 ⭐ (S) Отказы, корень проекта и пути машины в `src/core/refusal.py`, `src/core/config/` [FR-001] [FR-005]

## Phase 2: US1 - команда исполняется закрепленным выпуском (P1)

- [ ] T004 ⭐ (M) [US1] Лаунчер в `src/ah.py` [FR-001] [FR-002]
- [ ] T005 ⭐ (M) [US1] Загрузка и распаковка выпуска в `src/core/install/release.py` [FR-003]
- [ ] T006 ⭐ (M) [US1] Разбор `usage` и диспетчер команд в `src/core/cli/` [FR-004] [FR-005]

## Phase 3: US3 - загрузка расширений (P1)

- [ ] T007 ⭐ (M) [US3] Объявления выпуска, расширения и workflow в `src/core/registry/` [FR-010]
- [ ] T008 ⭐ (M) [US3] Сверка типов, вызов действия и `ah call` в `src/core/registry/` и `src/core/api/protocol.py` [FR-011]

## Phase 4: US2 - действующий конфиг (P1)

- [ ] T009 ⭐ (L) [US2] Слои, источники, секреты и правила слоев в `src/core/config/` и `src/core/api/config.py` [FR-006] [FR-007] [FR-008]
- [ ] T010 ⭐ (M) [US2] `ah config set` и `ah show config` в `src/core/config/` и `src/core/cli/` [FR-009]

## Phase 5: US5 - тексты и правила проекта (P2)

- [ ] T011 (M) [US5] Поиск текстов, `render`, `diff`, `ah show` и `ah eject` в `src/core/context/` и `src/core/install/` [FR-016]
- [ ] T012 (M) [US5] Реестр правил в `src/core/context/` [FR-017]

## Phase 6: US4 - установка и проверка (P2)

- [ ] T013 (M) [US4] Гейты вне запуска в `src/core/acceptance/` и `src/core/api/` [FR-018]
- [ ] T014 (L) [US4] Проверки doctor в `src/core/install/` [FR-012]
- [ ] T015 (L) [US4] `ah init`, `ah sync`, `ah upgrade` в `src/core/install/` [FR-013] [FR-014] [FR-015]
- [ ] T016 (S) [US4] Адреса выпуска и точки входа кода в `docs/core/README.md` [FR-003] [FR-011]

## Dependencies & Execution Order

Phase 1 блокирует остальное. T009 ждет T007. T013-T015 ждут T008 и T009.
