# Tasks: ядро 2.0 без движка

**Input**: [spec.md](spec.md), [plan.md](plan.md)

**Tests**: красные тесты уже в `tests/core/`. Тесты пишут фазы 7-10, 13 и 19: владелец разрешил их для разделения CLI, границы ядра, этапов workflow и запуска не только человеком.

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

## Phase 12: US8 - формат workflow из этапов: документы и контракт (P1)

- [X] T057 ⭐ (L) [US8] Три уровня, порядок этапов, `accept`, пропуск, один этап, методология и запуск по событию в `docs/maintainers/adr/` [FR-036] [FR-037] [FR-039] [FR-040] [FR-044] [FR-045]
- [X] T058 ⭐ (L) [US8] Схемы `workflow.yaml` и `stage.yaml`, раздел `workflows` конфига, пример `issue-dev` в `specs/20261222-073014-core-without-engine/plan.md` [FR-036] [FR-038] [FR-047] [FR-049]
- [X] T059 (M) [US8] События `engine/stage.*` в `src/engine/events.json`, поле `stage` в `src/engine/schemas/event.schema.json`, типы и `workflows.start` в `src/engine/api/`, флаги `--stage` и `--skip` в `src/engine/commands.json` [FR-040] [FR-042] [FR-048]
- [X] T060 (L) [US8] `docs/maintainers/architecture/`, диаграммы, `docs/maintainers/spec/README.md` и `docs/maintainers/spec/CONVENTIONS.md` [FR-036]

## Phase 13: US8 - перенос на этапы (P1)

Вторая часть того же PR. Схемы, файлы workflow, владельцы, конфиг и тесты меняются вместе: старый `workflow.yaml` новая схема не принимает. Исполнитель этапов, `--stage` и `--skip` остаются #280.

### Тесты

- [X] T061 ⭐ (L) [US8] `tests/engine/conftest.py`: `flow` пишет `workflow.yaml` и `stages/<этап>/stage.yaml` с контрактами, тестовые `t-flow` и другие собраны из этапов. По нему - `tests/engine/{test_engine,test_context,test_gates,test_hooks,test_journal,test_protocol,test_cli,test_install}.py`: владелец `t-flow.<этап>`, путь `stages/<этап>/contracts/`, метка `on` - место [FR-036] [FR-038]
- [X] T062 ⭐ (M) [US8] Новые сценарии исполнителя в `tests/engine/test_engine.py`: данные между этапами, один этап в двух местах, возврат из `accept` и предел `replies`, пять кругов двух мест, `next: end` и `fail`, `null` пропущенного места, `--skip` этапа, места и обязательного места, `--stage` с входами и без обязательного входа, событие на каждый пропуск, версия в `engine/run.started`. До #280 они красные, список назвать в PR [FR-038] [FR-039] [FR-040] [FR-041] [FR-042] [FR-047] [FR-048]
- [X] T063 ⭐ (M) [US8] `tests/engine/test_hooks.py`: на шаге с процедурой `stop` не продолжает сессию, сообщение человека не становится `engine/human.reply`, заход не считается; `tests/engine/test_gates.py`: гейты шага с процедурой получают отчет и дифф, файлы методологии не разбирают [FR-044]
- [X] T064 ⭐ (M) [US8] `tests/engine/{test_config,test_declarations}.py`: раздел `stages`, места `before` и `after`, `enabled: false` в проекте и в личном слое, у обязательного места, метки места и `<место>.<шаг>`, владелец-этап, свой этап проекта без копии и с занятым именем, расхождение версий копии; `eject` переносит этапы [FR-047] [FR-049]
- [X] T065 ⭐ (M) [US8] `tests/core/test_boundaries.py`: имена workflow и этапов берутся из каталогов. Запрещены имя workflow и `<workflow>.<этап>` в `src/engine/`, id другого workflow в файлах `src/workflows/<w>/`, id другого этапа и `.stages` в `stages/<s>/`. Имя - id перед `/` или значение `workflow` в `with`; свое имя разрешено. Случаи правила - рядом с нынешними, список запрещенных слов движка обновить: `develop`, `deploy` и `review` больше не workflow [FR-037]
- [X] T066 (M) [US8] `tests/workflows/develop/` - в `tests/workflows/issue_dev/`: `test_doctor.py` читает `workflows.issue-dev.settings.tests` и id `issue-dev/tests`, `test_workflow.py` проверяет этапы, `optional`, пределы и передачу данных. Новые `tests/workflows/{release,diagnose,reply}/test_workflow.py`: файлы проходят схемы, `with` совпадает со входами этапа, выражения читают объявленное [FR-036] [FR-045] [FR-046]
- [X] T067 (S) [US8] `tests/test_kit.py` и новый `tests/modules/cicd/test_types.py`: пути `workflows/*/stages/*/`, строки `triggers` с `stage`, `skip` и `on: event` [FR-042] [FR-045]

### Код и объявления

- [X] T068 ⭐ (L) [US8] `src/engine/schemas/{workflow,stage,config}.schema.json` из `plan.md`; в `src/engine/schemas/extension.schema.json` у процедуры остается только `prompt`; в `src/modules/methodology/types.py` уходит `StepsProcedure` [FR-036] [FR-044] [FR-049]
- [X] T069 ⭐ (L) [US8] `src/engine/owners.py`: владелец-workflow и владельцы-этапы, свои этапы проекта, метки мест и `<место>.<шаг>`, приемка вставленных мест и шагов; проверка файлов, которой нет в схеме, - в `src/engine/doctor/check_config.py` [FR-036] [FR-038] [FR-049]
- [X] T070 ⭐ (M) [US8] `src/core/registry/code.py`: общий код workflow - в корне его каталога, загрузчик делает каталог пакетом, импорты относительные; поиск текста и промпта проверяющего - у этапа, затем у workflow - в `src/core/context/texts.py` [FR-036]
- [X] T071 (S) [US8] Имя встроенного этапа в `.ah/workflows/<w>/stages/` без копии - отказ, разные версии копии и встроенного - находка: `src/engine/doctor/` [FR-047] [FR-049]
- [X] T072 (S) [US8] `src/engine/cli.py`: `ah workflow show` печатает порядок и этапы с источником каждого файла, `run` сверяет `--stage` и `--skip` с местами [FR-040] [FR-042]

### Workflow

- [X] T073 ⭐ (L) [US8] `src/workflows/issue_dev/`: `workflow.yaml` из `plan.md`, 10 этапов, контракты шагов по новым id. Контракты `plan/procedure` и `implement/procedure` задают вход, отчет и запрет git на запись, имен методологий, ее шагов и файлов в них нет; поле `registry` уходит из всех контрактов. Каталоги `develop`, `accept`, `plan` и `review` удаляются вместе с записью плана в задачу [FR-036] [FR-039] [FR-043] [FR-044]
- [X] T074 ⭐ (M) [US8] `src/workflows/release/` с этапами `cut`, `prerelease`, `checks`, `merge`, `deploy`, `back-merge`, `finished`, `failed`; каталог `deploy` удаляется [FR-045] [FR-046]
- [X] T075 (M) [US8] `src/workflows/diagnose/` и `src/workflows/reply/` из этапов [FR-036] [FR-045]
- [X] T076 (M) [US8] `src/modules/cicd/`: в `types.py` у строки `triggers` поля `stage` и `skip` и вид `on: event` с полем `event`, в `module.json` общее действие `event`; шаблоны заданий в `extensions/*/files/` запускают этапы; текст события у `src/modules/notify/` без старых имен [FR-042] [FR-045]
- [X] T077 (S) [US8] `src/modules/methodology/module.json`: описание гейта `requirements-registry`, который сам сверяет строки реестра с диффом [FR-044]

### Документы

- [X] T078 (M) [US8] `docs/engine/README.md`: этапы, места, `--stage`, `--skip`, раздел `stages` конфига, свой этап; `docs/core/README.md`: каталоги `doctor/` этапов. Примеры `docs/maintainers/spec/machine/effective-config.yaml` и `docs/maintainers/spec/project/{github,gitlab}/.ah/config.yaml` - по новым ключам [FR-036] [FR-049]
- [X] T079 (S) [US8] Старых имен нет в `src/`, `docs/` и `tests/`: `workflow develop`, `develop/`, `review/round`, `uses: workflow`, `skill: false`. Остаются ветка `develop` и сравнение с 1.x [FR-037]

## Phase 14: US8 - правки по ревью workflow из этапов (P1)

Проверки файлов зеленые сразу. Сценарии исполнителя красные до #280.

### Движок и ядро

- [X] T080 ⭐ (M) [US8] `src/engine/{checks,inputs,expressions}.py` и схемы: тип `integer`, сверка значений и умолчаний с типом, `null` на входе, корни выражений, событие шага `wait`, обязательный `with`; `tests/engine/test_config.py` [FR-057]
- [X] T081 (M) [US8] `src/engine/cli.py`: вход из другого места и пустые имена у `--stage` и `--skip`, приведение типа флага, нужные модули при `--stage`, поле `expects`; `tests/engine/test_cli.py` [FR-042] [FR-057]
- [X] T082 (S) [US8] `Config.owner` в `src/core/config/effective.py` вместо двух поисков владельца [FR-058]
- [X] T083 ⭐ (M) [US8] `src/engine/places.py` и `ah workflow show`: переходы через вставки `before` и `after`; схемы и `tests/engine/{test_context,test_engine}.py` [FR-052]
- [X] T084 ⭐ (M) [US8] `src/engine/api/types.py`: `StageData.step` и `reason`, `StageFailed.step`, `task` в `StepContext` и `StepGateInput`, правило повторного отчета о требованиях; параметр `env` действия `shell`; сценарии в `tests/engine/test_engine.py` [FR-050] [FR-051] [FR-053]

### Workflow

- [X] T085 ⭐ (L) [US8] `src/workflows/issue_dev/`: `task` и `plan-text`, свое чтение задачи в `review` и `verify`, возврат в `start`, `advice` в `ready`, одобренная голова в `finish`, контракты; `issue` у `Change` в `src/modules/git/types.py` [FR-050] [FR-053] [FR-054] [FR-055] [FR-056]
- [X] T086 (M) [US8] `src/workflows/release/`: причина падения из места, `expects`, переменные `AH_VERSION`, `AH_REF`, `AH_MODE`; `src/workflows/{diagnose,reply}/`: первый разбор, числовые входы [FR-046] [FR-051] [FR-057]
- [X] T087 (S) [US8] Входы из события хостинга: `src/modules/cicd/types.py`, `docs/maintainers/adr/0015-project-ci.md` [FR-055]

### Документы

- [X] T088 (M) [US8] ADR 0001, 0003, 0006, 0011, 0015, `docs/maintainers/architecture/`, `docs/engine/README.md` [FR-050] [FR-051] [FR-052] [FR-053] [FR-054] [FR-056]

## Phase 15: US8 - данные этапов в хранилище проекта (P1)

Проверки файлов зеленые сразу. Сценарии исполнителя красные до #280.

### Движок

- [X] T089 ⭐ (L) [US8] `src/engine/schemas/{workflow,stage,config}.schema.json`: `data`, `reads`, `writes`, `expects` у входа этапа, список переходов `onFailure`; поля `task` и `outputs` этапа удалены [FR-036] [FR-050] [FR-059]
- [X] T090 ⭐ (L) [US8] `src/engine/data.py` и `src/engine/checks.py`: объявления, типы и источник обязательных данных на каждом пути; `tests/engine/test_config.py` [FR-059] [FR-060] [FR-065]
- [X] T091 (M) [US8] `src/engine/cli.py` и `src/engine/inputs.py`: данные флагами при `--stage`, JSON у составных типов, `expects`, `--skip` в сверке источников; `tests/engine/test_cli.py` [FR-042] [FR-057] [FR-063]
- [X] T092 ⭐ (M) [US8] `src/engine/api/`: `data.py`, `StageFailure`, данные в событиях конца этапа и начала запуска, `journal.read` без событий чужих мест; сценарии в `tests/engine/test_engine.py` [FR-051] [FR-061] [FR-064]
- [X] T093 (S) [US8] `tests/core/test_boundaries.py`: имен данных нет в `src/core/` и `src/engine/` [FR-037] [FR-059]

### Workflow

- [X] T094 ⭐ (L) [US8] `src/workflows/issue_dev/`: 15 имен данных, `with` - только параметры и предмет приемки, переходы `verify` по `task-edit`; `base` у `StartOut`, `editedByHuman` у `Issue` [FR-050] [FR-054] [FR-055] [FR-056] [FR-062]
- [X] T095 (M) [US8] `src/workflows/{release,diagnose,reply}/`: данные вместо выходов, `failure` у `failed`, `expects` у `deploy` [FR-046] [FR-051] [FR-057]
- [X] T096 (S) [US8] `tests/workflows/`: у каждого имени данных есть источник и читатель, пропуски, `--stage` и свой этап с планом [FR-060] [FR-063] [FR-065]

### Документы

- [X] T097 (M) [US8] ADR 0003, 0005, 0009, 0011, 0015, `docs/maintainers/architecture/`, `docs/maintainers/spec/`, `docs/engine/README.md` [FR-059] [FR-061]

## Phase 16: US6 - команда CLI отдельным файлом (P1)

- [X] T098 ⭐ (M) [US6] Файл команды по объявлению и сверка файлов с объявлением: `src/core/registry/declarations.py`, `src/core/cli/__init__.py`, разбор и вывод в `src/core/cli/console/` [FR-020] [FR-021] [FR-066]
- [X] T099 ⭐ (M) [US6] Команды ядра в `src/core/cli/<команда>.py`; `src/ah.py` исполняет `version` и `install` теми же файлами; закрепленный выпуск - в `src/core/install/release.py`, вопросы `ah init` - функцией от вызывающего в `src/core/install/setup.py` [FR-066] [FR-067]
- [X] T100 ⭐ (M) [US6] Команды движка в `src/engine/cli/<команда>.py`; проверки запуска и отказ без исполнителя в `src/engine/launch.py`, копия workflow в `src/engine/eject.py`, поиск workflow по имени в `src/engine/places.py` [FR-066] [FR-067]
- [X] T101 (S) [US6] Команды модулей в `src/modules/{agents,cicd,git,tools}/cli/<команда>.py` [FR-066]
- [X] T102 (S) [US6] `tests/core/`: сломанный файл, команда без файла, файл без объявления, границы `cli` [FR-021] [FR-066] [FR-067]
- [X] T103 (S) [US6] ADR 0001 и 0002, `docs/maintainers/architecture/`, `docs/maintainers/spec/`, `docs/core/README.md`, `docs/engine/README.md` [FR-066]

## Phase 17: US7 - хранилище за контрактом (P1)

- [X] T104 ⭐ (L) [US7] `src/core/storage/`: контракт с гарантиями и адаптер SQLite; `tests/core/test_storage.py` по обоим адаптерам, второй - `tests/core/file_storage.py` [FR-068] [FR-069] [FR-070]
- [X] T105 ⭐ (M) [US7] Записи `ah sync` службой: `src/core/journal/machine.py`, `src/core/install/sync.py`; `tests/core/test_sync.py`, границы в `tests/core/test_boundaries.py` [FR-015] [FR-068]
- [X] T106 (S) [US7] Каталог состояния вместо файла базы: `src/modules/cicd/`, `src/engine/api/types.py` [FR-072]

## Phase 18: US7 - журнал запуска: выгрузка, удаление, id (P1)

Объявления, типы и сценарии. Тела функций - #280, до них сценарии с запуском красные.

- [X] T107 ⭐ (L) [US7] Поля событий для разбора инцидента: `src/engine/api/types.py`, `src/engine/schemas/{event,module,workflow}.schema.json`, `artifact` в `module.json` модулей `git` и `tracker` [FR-075] [FR-076] [FR-077]
- [X] T108 ⭐ (M) [US7] Команды `log show`, `log export`, `log prune` в `src/engine/cli/`, службы в `src/engine/journal/`, взаимоисключающие флаги и целые числа в `src/core/cli/console/usage.py` [FR-071] [FR-073] [FR-074]
- [X] T109 (S) [US7] `src/engine/doctor/check_journal_size.py` [FR-078]
- [X] T110 (M) [US7] `tests/engine/test_log.py`, сценарии ленты - на сырых записях [FR-073] [FR-074] [FR-075] [FR-076]
- [X] T111 (M) [US7] ADR 0009 заново, ADR 0003, 0005, 0015, 0017, `docs/maintainers/architecture/`, `docs/maintainers/spec/`, `docs/engine/README.md` [FR-068] [FR-071] [FR-075]

## Phase 19: US8 - запуск начинает не только человек (P1)

Контракты, документы и сценарии. Разбор сообщения и запись источника - #280, до них сценарии с запуском красные.

- [X] T112 ⭐ (S) [US8] Источник `session`, ключи `stage` и `skip` в `sources`, порядок источников в `src/engine/api/types.py`; описания в `src/engine/{hooks,commands}.json`, `src/engine/schemas/{registry,workflow}.schema.json`, `src/modules/agents/types.py` [FR-079] [FR-080] [FR-081] [FR-082]
- [X] T113 (S) [US8] `src/workflows/`: комментарии входов и контракты шагов не называют человека единственным, кто передает флаги [FR-079]
- [X] T114 ⭐ (M) [US8] `tests/engine/test_{engine,hooks}.py`, `tests/workflows/issue_dev/test_workflow.py`: все флаги аргументом команды, сообщение не от человека, порядок источников, команда человека не от человека [FR-079] [FR-080] [FR-081] [FR-082] [FR-083]
- [X] T115 (M) [US8] ADR 0006 и 0007, `docs/maintainers/architecture/`, `docs/engine/README.md` [FR-079] [FR-083]

## Phase 20: US7, US8 - контракты для исполнителя по ревью (P1)

Сценарии с запуском красные до #280, проверки файлов зеленые сразу.

- [X] T116 ⭐ (M) [US8] Какой запуск продолжить: `kind: branch`, `--id`, `src/engine/{commands.json,data.py}`, `src/engine/api/{types,workflows}.py`, `tests/engine/test_{continue,hooks}.py`, ADR 0009 [FR-084] [FR-085] [FR-086]
- [X] T117 ⭐ (M) [US8] Условие у `checks`, функции и длительность, `retry` у `wait`: `src/engine/{checks,expressions}.py`, `src/engine/schemas/`, `tests/engine/test_{config,declarations,gates}.py` [FR-087] [FR-088]
- [X] T118 (M) [US8] `src/workflows/`: этапы без трекера и без задачи, `rollback.failed` при старой версии, `wait-ci` без `retry`; `tests/workflows/` [FR-087] [FR-088]
- [X] T119 (M) [US7] Значения слотов `Slots`: `src/core/api/types.py`, `src/core/context/texts.py`, `src/modules/{git,tracker}/types.py`, `tests/workflows/test_slots.py` [FR-016]
- [X] T120 (S) [US7] Каталог состояния машины с номером формата: `src/core/journal/machine.py`, `tests/core/test_sync.py` [FR-071]
- [X] T121 (M) [US7] ADR 0004, 0005, 0006 и 0009, `docs/maintainers/architecture/`, `docs/engine/README.md`, `docs/core/README.md` [FR-084] [FR-087]

## Phase 21: US6, US7 - раскладка каталогов (P1)

- [X] T122 (S) [US8] `src/workflows/issue_dev/stages/ready/stage.yaml`: шаг `ci` не идет при `checks: none`; `tests/workflows/issue_dev/test_workflow.py` [FR-087]
- [X] T123 ⭐ (L) [US6] Команды в `src/{core,engine}/commands/` и `src/modules/{agents,cicd,git,tools}/commands/`, механизм в `src/core/cli/`, поиск файла в `src/core/registry/declarations.py` [FR-066] [NFR-005]
- [X] T124 (M) [US7] `src/core/lib/`, `src/core/storage/database.py`, `src/core/install/sync_records.py`, `src/core/api/secrets.py`, `src/engine/{definition,run}/`, `files/` и `snippets/` расширений `cicd` [NFR-005]
- [X] T125 (M) [US7] Правило раскладки и импорты `core/lib` в `tests/core/test_boundaries.py`; ADR 0001, 0002 и 0009, `docs/`, спека и план [NFR-002] [NFR-005]

## Phase 22: US4, US7 - проверки отдельно, краткие описания (P1)

- [X] T126 (S) [US4] Общий код проверок doctor и их запуск - `src/core/doctor/{shared,run}.py`, в `src/core/install/` их нет [FR-012] [NFR-005]
- [X] T127 (S) [US7] `description` только там, где его читают, до 8 слов; условия - в документах и комментариях - `src/**/*.{json,yaml}`, контракты шагов, фикстуры
- [X] T128 (S) [US7] Docstring - одна фраза, неочевидное - комментарием - `src/**/*.py`, `tests/`
- [X] T129 (S) [US7] Правило об описаниях и docstring и его тест - `CONVENTIONS.md`, `modules.md`, `tests/core/test_descriptions.py`

## Phase 23: US8 - свои флаги у каждого запуска (P1)

Сценарии с запуском красные до #280, проверки файлов зеленые сразу.

- [X] T130 (S) [US7] Гонка первых `ah sync` в каталоге состояния: `src/core/install/sync_records.py`
- [X] T131 ⭐ (M) [US8] Флаги и события: `src/engine/api/{types,workflows}.py`, `src/engine/journal/export.py`, `task: true` и `kind: base` в `src/engine/schemas/workflow.schema.json`, логический флаг без значения в `src/core/cli/usage.py` [FR-081] [FR-089] [FR-090]
- [X] T132 (S) [US7] База в `core.api.gates.run`: `src/core/{api,gates}/gates.py`, `tests/core/test_gates.py` [FR-092]
- [X] T133 ⭐ (M) [US8] Мерж агентом без человека: `src/workflows/issue_dev/`, контракт `ready`, `src/modules/{git,cicd}/types.py`, `tests/workflows/` [FR-056]
- [X] T134 ⭐ (M) [US8] Сценарии: `tests/engine/test_{parallel,continue,hooks}.py` [FR-085] [FR-089] [FR-090] [FR-091]
- [X] T135 (M) [US8] ADR 0003, 0006, 0007 и 0009, `docs/maintainers/architecture/`, `docs/engine/README.md` [FR-081] [FR-085]

## Phase 24: US8 - смена флага посреди этапа, привязка сессии (P1)

- [X] T136 ⭐ (M) [US8] Проход места заново, `.steps` текущего прохода, пропуск закрывает данные: `src/engine/api/types.py`, `src/engine/events.json`, `src/engine/definition/{data,checks}.py` [FR-090] [FR-093] [FR-094]
- [X] T137 ⭐ (M) [US8] Данные между заходами, `--link` до закрытия задачи, база PR у ревью, предел `verify`: `src/workflows/issue_dev/`, повтор действий в `src/modules/{git,tracker}/types.py`, `tests/workflows/` [FR-090] [FR-092] [FR-095]
- [X] T138 ⭐ (M) [US8] Привязка по выводу своего вызова: `src/engine/api/types.py`, `tests/engine/test_hooks.py` [FR-091]
- [X] T139 (M) [US8] Сценарии: `tests/engine/test_{config,continue,engine,parallel}.py` [FR-084] [FR-090] [FR-093] [FR-094]
- [X] T140 (M) [US8] ADR 0003, 0005, 0007, 0009 и 0018, `docs/maintainers/architecture/system.md`, `docs/engine/README.md` [FR-090] [FR-091]

## Phase 25: US8 - место повторяется, только если значение уже использовано (P1)

- [X] T141 ⭐ (M) [US8] Когда место проходят заново, `changed` у `engine/stage.restarted`: `src/engine/api/types.py`, ADR 0003, 0006 и 0009, `docs/maintainers/architecture/system.md`, `docs/engine/README.md` [FR-090] [FR-095]
- [X] T142 (S) [US8] `checks` читает приемка шага `ready`, а не его `with`: `src/workflows/issue_dev/stages/ready/stage.yaml`, `tests/workflows/issue_dev/test_workflow.py` [FR-090]
- [X] T143 (S) [US8] Сценарии: `tests/engine/test_continue.py` [FR-090] [FR-095]

## Phase 26: US8 - сессия управляет запусками, которые начала (P1)

- [X] T144 ⭐ (M) [US8] Начавшая сессия и автор команды: `src/engine/api/types.py`, `src/engine/{commands,events}.json`, `src/engine/schemas/core.schema.json`, `src/engine/journal/export.py` [FR-083] [FR-096] [FR-097]
- [X] T145 ⭐ (M) [US8] Сценарии: `tests/engine/test_{declarations,engine,hooks,log}.py` [FR-096] [FR-097] [FR-098]
- [X] T146 (M) [US8] ADR 0005, 0006, 0007, 0009 и 0018, `docs/maintainers/architecture/`, `docs/engine/README.md` [FR-096] [FR-097] [FR-098]

## Phase 27: US8 - возврат к первому затронутому шагу (P1)

- [X] T147 ⭐ (M) [US8] Шаг возврата в `engine/stage.restarted`, сравнение приемки: `src/engine/api/types.py`, `src/modules/git/types.py` [FR-090] [FR-093]
- [X] T148 ⭐ (S) [US8] Сценарии: `tests/engine/test_continue.py` [FR-090]
- [X] T149 (M) [US8] ADR 0003, 0006 и 0009, `docs/maintainers/architecture/system.md`, `docs/engine/README.md` [FR-090]

## Phase 28: US8 - команда человека в любой сессии (P1)

- [X] T150 ⭐ (S) [US8] `human-command` вне запуска, `context` у `session-bind`: `src/engine/api/types.py` [FR-083] [FR-086] [FR-091]
- [X] T151 ⭐ (S) [US8] Сценарии: `tests/engine/test_hooks.py` [FR-083] [FR-086] [FR-091]
- [X] T152 (S) [US8] ADR 0006, 0007 и 0009, `docs/maintainers/architecture/system.md`, `docs/engine/README.md` [FR-083] [FR-091]

## Phase 29: US8 - новое значение после перехода назад (P1)

- [X] T153 ⭐ (S) [US8] Что сбрасывает переход назад: `src/engine/api/types.py`, ADR 0009, `docs/maintainers/architecture/system.md`, `docs/engine/README.md` [FR-090] [FR-093]
- [X] T154 (S) [US8] Место круга выбирает один шаг: `src/workflows/issue_dev/stages/review/stage.yaml`, `tests/workflows/issue_dev/test_workflow.py` [FR-090]
- [X] T155 ⭐ (S) [US8] Сценарии: `tests/engine/test_continue.py` [FR-090]

## Dependencies & Execution Order

Phase 1 блокирует остальное. T009 ждет T007. T013-T015 ждут T008 и T009. Фаза 7 идет после остальных: T018 и T019 ждут T017, T020 и T021 ждут T019. Фаза 8 ждет документов границы: T024 блокирует T025-T033, T027 ждет T025 и T026, T028 и T029 ждут T027. Фазы 9 и 10 ждут фазу 8, фаза 11 - фазу 10. Фаза 13 ждет фазу 12: тесты T061-T067 идут первыми, T068 и T069 блокируют остальной код, T070 блокирует T073. Фаза 13 - один набор: по частям схемы и файлы workflow не сходятся. Фаза 14 ждет фазу 13, T085 и T086 ждут T080 и T084. Фаза 15 ждет фазу 14: T094 и T095 ждут T089 и T090, T091 ждет T090. Фаза 16 ждет фазу 15: T099-T101 ждут T098. T045 ждет T044, T051 и T052 идут последними в коде: тест границ зеленый, когда закрыты T023-T050. Фаза 17 идет после фазы 16: T105 и T106 ждут T104. Фаза 18 ждет фазу 17, T108 и T110 ждут T107. Фаза 19 ждет фазу 15, T114 ждет T112. Фаза 20 ждет фазу 19, T118 ждет T117. Фаза 21 ждет фазу 20, T125 ждет T123 и T124. Фаза 22 ждет фазу 21, T129 ждет T127 и T128. Фаза 23 ждет фазу 22, T133 и T134 ждут T131. Фаза 24 ждет фазу 23, T137 и T139 ждут T136. Фаза 25 ждет фазу 24, T142 и T143 ждут T141. Фаза 26 ждет фазу 25, T145 ждет T144. Фаза 27 ждет фазу 25, T148 ждет T147. Фаза 28 ждет фазу 26, T151 ждет T150. Фаза 29 ждет фазу 27, T154 и T155 ждут T153.
