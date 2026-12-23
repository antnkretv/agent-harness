# Tasks: ядро 2.0 без движка

**Input**: [spec.md](spec.md), [plan.md](plan.md)

**Tests**: красные тесты уже в `tests/core/`. Тесты пишут фаза 7 и фазы 8-10: владелец разрешил их для разделения CLI и границы ядра.

## Phase 1: Основа

- [X] T001 ⭐ (M) [P] PyYAML закрепленной зависимостью в `pyproject.toml` и обертка YAML 1.2 с правкой текста в `src/core/lib/yaml.py` [FR-006] [FR-009]
- [X] T002 ⭐ (M) [P] Валидатор схем в `src/core/lib/json_schema.py` [FR-002] [FR-007] [FR-010]
- [X] T003 ⭐ (S) Отказы, корень проекта и пути машины в `src/core/refusal.py`, `src/core/config/` [FR-001] [FR-005]

## Phase 2: US1 - команда исполняется закрепленным выпуском (P1)

- [X] T004 ⭐ (M) [US1] Лаунчер в `src/ah.py` [FR-001] [FR-002]
- [X] T005 ⭐ (M) [US1] Загрузка и распаковка выпуска в `src/core/install/release.py` [FR-003]
- [X] T006 ⭐ (M) [US1] Разбор `usage` и диспетчер команд в `src/core/cli/` [FR-004] [FR-005]

## Phase 3: US3 - загрузка расширений (P1)

- [X] T007 ⭐ (M) [US3] Объявления выпуска, расширения и workflow в `src/core/registry/` [FR-010]
- [X] T008 ⭐ (M) [US3] Сверка типов, вызов действия и `ah call` в `src/core/registry/` и `src/core/api/protocol.py` [FR-011]

## Phase 4: US2 - действующий конфиг (P1)

- [X] T009 ⭐ (L) [US2] Слои, источники, секреты и правила слоев в `src/core/config/` и `src/core/api/config.py` [FR-006] [FR-007] [FR-008]
- [X] T010 ⭐ (M) [US2] `ah config set` и `ah show config` в `src/core/config/` и `src/core/cli/` [FR-009]

## Phase 5: US5 - тексты и правила проекта (P2)

- [X] T011 (M) [US5] Поиск текстов, `render`, `diff`, `ah show` и `ah eject` в `src/core/context/` и `src/core/install/` [FR-016]
- [X] T012 (M) [US5] Реестр правил в `src/core/context/` [FR-017]

## Phase 6: US4 - установка и проверка (P2)

- [X] T013 (M) [US4] Гейты вне запуска в `src/core/gates/` и `src/core/api/` [FR-018]
- [X] T014 (L) [US4] Проверки doctor в `src/core/install/` [FR-012]
- [X] T015 (L) [US4] `ah init`, `ah sync`, `ah upgrade` в `src/core/install/` [FR-013] [FR-014] [FR-015]
- [X] T016 (S) [US4] Адреса выпуска и точки входа кода в `docs/core/README.md` [FR-003] [FR-011]

## Phase 7: US6 - команды по владельцам, CLI модуля в модуле (P1)

- [X] T017 ⭐ (S) [US6] Имена команд запуска и раздел `commands` модулей в `src/core/commands.json`, `src/core/schemas/`, `src/modules/{cicd,git,tools}/module.json` [FR-019] [FR-020]
- [X] T018 ⭐ (M) [US6] Разбор по владельцу, справка и команды запуска отдельным файлом в `src/core/cli/` [FR-004] [FR-019]
- [X] T019 ⭐ (M) [US6] Вызов `cli.py`, занятое имя, разбор аргументов и общие функции в `src/core/cli/modules.py`, `src/core/registry/declarations.py`, `src/core/api/cli.py` [FR-020] [FR-021] [FR-022]
- [X] T020 (S) [US6] CLI модулей в `src/modules/{cicd,git,tools}/cli.py` [FR-020] [FR-022]
- [X] T021 (S) [US6] Имена команд и сценарии CLI модуля, занятого и старого имени в `tests/core/` [FR-019] [FR-020] [FR-021]
- [X] T022 (M) [P] [US6] Старые имена в `src/`, `docs/maintainers/` и диаграммах, решение в `docs/maintainers/adr/0001-parts-and-boundaries.md` и `docs/maintainers/adr/0002-module-contract.md`, команда модуля в `docs/core/README.md` [FR-019] [FR-020]

## Phase 8: US7 - части комплекта и движок (P1)

Второй этап #283. Код исполнителя, журнала и диспетчера хуков остается #280: здесь переезжают объявления, типы, схемы и то, что уже написано.

- [X] T023 ⭐ (L) [US7] Тесты движка из `tests/core/{test_engine,test_hooks,test_journal,test_protocol,test_process,test_gates,test_context,test_config,test_install,test_declarations,test_cli}.py` и `conftest.py` - в `tests/engine/`; сценарии загрузки части в `tests/core/` [FR-023] [FR-024]
- [X] T024 ⭐ (L) [US7] Загрузка частей по `parts`: `src/kit.json`, `src/core/schemas/kit.schema.json`, `src/core/registry/declarations.py`, схемы из нескольких каталогов в `src/core/lib/json_schema.py`, тексты части в `src/core/messages.py`, типы части в `src/core/registry/typecheck.py`, контекст действия от вызывающего в `src/core/registry/calls.py` [FR-023]
- [X] T025 ⭐ (L) [US7] Объявления движка `src/engine/{commands,events,hooks,doctor}.json`, `src/engine/messages.env`, `src/engine/schemas/`: события `engine/*`, разделы `roles`, `workflows`, `engine`, поля `hooks`, `requires`, `fallback`, `procedures`, `taskLock`, `human`; из `src/core/{commands,doctor}.json`, `src/core/messages.env` и `src/core/schemas/` они уходят. Без `hook.rewritten`, `rewrite`, `session.end`, `compact.before` [FR-024] [FR-035]
- [X] T026 ⭐ (L) [US7] Типы и функции запуска в `src/engine/api/`: запуск, журнал, хуки, отчет, контекст, `workflows.start` без слов CI и PR; в `src/core/api/{types,journal,context,workflows,__init__}.py` остается общее [FR-024]
- [X] T027 ⭐ (L) [US7] Владельцы части: `src/engine/owners.py`, вид владельца строкой в `src/core/registry/declarations.py`, обход владельцев в `src/core/config/effective.py`, `src/core/api/config.py`, `src/core/gates/gates.py`, `src/core/context/texts.py`, `src/core/install/{setup,eject,sync}.py` [FR-025]
- [X] T028 ⭐ (M) [US7] Проверки doctor движка `config`, `input-needs`, `registry` из `src/core/install/checks.py` - в `src/engine/doctor/`; общий исполнитель в `src/core/install/doctor.py` [FR-012] [FR-025]
- [X] T029 ⭐ (M) [US7] Команды части тем же путем, что у модуля: `src/core/cli/{__init__,usage,commands,modules}.py`, `src/engine/cli.py` вместо `src/core/cli/workflow.py`; `ah workflow show`, `rules`, `eject` [FR-004] [FR-016] [FR-019]
- [X] T030 (M) [US7] Реестр правил и его схема из `src/core/context/rules.py` и `src/core/schemas/registry.schema.json` - в `src/engine/context/` и `src/engine/schemas/`; роли и шаги в схеме - строки без имен workflow [FR-017]
- [X] T031 (S) [US7] Строка о состоянии запуска убрана из `src/core/install/setup.py`; `.gitignore` движка в `.ah/worktrees/` пишет #280 вместе с кодом, который создает этот каталог [FR-024]
- [X] T032 (M) [US7] Импорт типов движка в `src/modules/*/types.py`, путь `src/engine/prompts/` в `src/workflows/*/contracts/*.md`, ссылки на переехавшие файлы в `docs/` [FR-024]
- [X] T033 (S) [US7] Слова о задаче, шаге и запуске в `src/core/commands.json`, `src/core/doctor.json`, `src/core/api/gates.py`, `src/core/journal/__init__.py`, `src/core/context/__init__.py` [FR-024]

## Phase 9: US7 - знание модулей у модулей (P1)

Третий этап #283, как и фаза 10.

- [X] T034 ⭐ (M) [US7] `extensions.layers`, `ask` и `labels` в `src/core/schemas/module.schema.json` и `src/core/schemas/core.schema.json`; `src/core/names.py`, `src/core/config/{effective,edit}.py`, `src/core/install/{setup,sync,checks}.py` и вопросы в `src/core/commands.json` без имен `agents`, `tracker`, `methodology` [FR-026]
- [X] T035 ⭐ (M) [US7] Поле `silent`: `src/ah.py`, `src/core/cli/__init__.py`, `src/core/cli/modules.py`, загрузка одного модуля; команды `ah agents hook` и `ah agents add` в `src/modules/agents/cli.py` вместо `ah hook` и `ah sync --agent`; `add` сразу раскладывает файлы [FR-028]
- [X] T036 (L) [US7] `agents`: проверка возможностей и файлов правил вне реестра, раскладка и маски правил в `src/modules/agents/`; из `extension.json` агентов ушли `rewrite`, `session.end`, `compact.before`, имя поля Cursor - из типов движка [FR-032] [FR-035]
- [X] T037 (M) [US7] `base` в `src/core/schemas/config.schema.json`, `src/core/context/git.py` и `src/core/api/context.py` вместо `git.base`; `CommitFields` в `src/modules/git/types.py`, поле `commit` в `src/engine/schemas/step-report.schema.json` непрозрачное [FR-029] [FR-032]
- [X] T038 (M) [US7] `cwd` гейта в `src/core/schemas/module.schema.json`, `src/core/gates/gates.py`, `src/modules/stack/extensions/*/extension.json`; `facts` и `step` удалены из схемы; `init` модуля `stack` называет команды долгих тестов находкой [FR-029] [FR-035]
- [X] T039 (M) [US7] Метки `on` вместо `ci`: `src/core/api/gates.py`, `src/core/gates/gates.py`, `src/core/install/setup.py`, `src/core/schemas/config.schema.json`, `labels` в `src/modules/cicd/module.json`, проверка неизвестной метки в `src/core/install/checks.py` [FR-027]
- [X] T040 (M) [US7] `procedures` и действие `detect` в схеме движка без имен шагов, типы `detect` в `src/engine/api/types.py`, `src/modules/methodology/types.py`; приоритет методологии убран из `src/core/context/texts.py`, слово о трекере - из `src/core/schemas/extension.schema.json` [FR-032]
- [X] T041 (M) [US7] Общее действие `servers` вместо ключа `servers` схем ядра и `core.api.call_each`: `src/core/api/protocol.py`, `src/modules/{tools,observability,environments,stack}/`; действие ролей `tools` - `role-servers` [FR-031] [FR-032]
- [X] T042 (M) [US7] Общие действия `logs` и `event`: `Logs*` в `src/engine/api/types.py`, `src/modules/cicd/types.py`, `event` и полные имена событий в `src/modules/notify/` [FR-031]
- [X] T043 (S) [US7] `releases` в `src/kit.json` и `src/core/install/release.py`; комментарии и описания с чужими именами в `src/core/config/effective.py` и `src/core/api/types.py` [FR-032]

## Phase 10: US7 - workflow и личный слой (P1)

- [X] T044 ⭐ (M) [US7] Настройка `tests` и ее проверка у `develop`: `src/workflows/develop/{workflow.yaml,types.py,doctor/}`, раздел `doctor` в `src/engine/schemas/workflow.schema.json`; `tests.kinds`, `scenario.schema.json`, имена `environments` и `tools` ушли из `src/core/` [FR-032]
- [X] T045 ⭐ (M) [US7] `layer: project` у входов и настроек `src/workflows/{develop,review,accept}/workflow.yaml`, от которых зависит исход гейта, у разделов `stack`, `security`, `docs` и настройки `agents.permissions`, у раздела шагов в `src/engine/schemas/config.schema.json`; сверка по пометке в `src/core/config/effective.py` и `src/core/install/checks.py` [FR-030]
- [X] T046 ⭐ (S) [US7] Предел `rounds` у всех шагов цикла, включая `review`, в `src/workflows/develop/workflow.yaml` и шагов вложенного `src/workflows/review/workflow.yaml`; сценарий пяти кругов в `tests/engine/` [FR-033]
- [X] T047 (M) [US7] Список требований, события `engine/requirement.*` и поле отчета `added` у движка; объявления убраны из `src/workflows/{develop,accept}/workflow.yaml` [FR-024]
- [X] T048 ⭐ (L) [US7] Доработка в сессии: из `src/workflows/develop/workflow.yaml` ушли вход `from`, шаги `resume`, `resume-switch`, `state`, шаблон `src/workflows/develop/templates/state.md`; из `src/workflows/accept/workflow.yaml` - ветка открытого PR; из `src/modules/cicd/types.py` - событие `review`; из `src/modules/git/types.py` - `since` у `squash`; ожидание вердикта и мержа спрашивает действие `git` [FR-034]
- [X] T049 (S) [US7] `core/run.*`, `core/human.reply`, `.run.ci`, `git.base` и слова о ядре в `src/workflows/*/workflow.yaml` и их контрактах; уборка влитых задач - только шаг `cleanup` [FR-024] [FR-032]
- [X] T050 (S) [US7] Примеры `docs/maintainers/spec/project/{github,gitlab}/.ah/config.yaml` и `docs/maintainers/spec/machine/` по новой схеме [FR-027] [FR-029]
- [X] T051 ⭐ (M) [US7] Свои тестовые модули вместо настоящих `agents`, `git`, `cicd` и нейтральные имена в `tests/core/`; протокол действий проверяется вызовом действия, а не запуском workflow [FR-023] [FR-032]
- [X] T052 ⭐ (M) [US7] Тест границ `tests/core/test_boundaries.py`: в `src/core/` нет имен движка, модулей, расширений и workflow, в `src/engine/` - модулей и workflow, импорт идет вниз [FR-023] [FR-032]
- [X] T053 (S) [US7] Сверка `docs/core/README.md` с кодом, справка движка `docs/engine/README.md` [FR-024]

## Phase 11: US4 - папка doctor/ как реестр проверок (P2)

- [X] T054 (M) [US4] Проверки ядра по файлу в `src/core/doctor/`, общие функции в `src/core/install/checks.py`, поиск файлов в `src/core/install/doctor.py`; `src/core/doctor.json`, `src/engine/doctor.json`, разделы `doctor` в `module.json`, `extension.json`, `workflow.yaml` и схемах удалены [FR-012] [FR-025]
- [X] T055 (S) [US4] Заготовки ненаписанных проверок модулей и расширений в `src/modules/**/doctor/`, описания из объявлений - в docstring файлов [FR-012]
- [X] T056 (S) [US4] Сценарий "файл в папке владельца становится проверкой" в `tests/core/test_install.py`; справки, соглашения, ADR 0001 и 0002 [FR-012]

## Dependencies & Execution Order

Phase 1 блокирует остальное. T009 ждет T007. T013-T015 ждут T008 и T009. Фаза 7 идет после остальных: T018 и T019 ждут T017, T020 и T021 ждут T019. Фаза 8 ждет документов границы: T024 блокирует T025-T033, T027 ждет T025 и T026, T028 и T029 ждут T027. Фазы 9 и 10 ждут фазу 8, фаза 11 - фазу 10. T045 ждет T044, T051 и T052 идут последними в коде: тест границ зеленый, когда закрыты T023-T050.
