# Соглашения пакета

Соглашения контрактов agent-harness 2.0.0 в `src/` и примеров файлов проекта и машины.

## Источники

- Снимок архитектуры и ADR: [architecture/](../architecture/README.md) и [adr/](../adr/README.md). Других источников нет.

## Раскладка пакета

Контракты комплекта лежат в `src/` репозитория по путям выпуска, примеры файлов проекта и машины - в `docs/maintainers/spec/`. Пути ниже - от корня репозитория.

```text
src/core/schemas/                      JSON Schema форматов файлов
src/core/api/                          core.api: types.py и функции по темам
src/kit.json                           версия выпуска, части, Python, системы, схемы
src/core/                              commands.json, messages.env, cli/, doctor/
src/engine/                            commands.json, events.json, hooks.json, messages.env, schemas/, prompts/, cli/, doctor/
src/engine/api/                        engine.api: types.py и функции по темам
src/modules/<m>/                       module.json, types.py, cli/, templates/, extensions/<e>/extension.json и files/
src/workflows/<w>/                     workflow.yaml, types.py, messages.py, общие gates/, prompts/ и templates/
src/workflows/<w>/stages/<s>/          stage.yaml, contracts/<шаг>.md, templates/<имя>.md, свои gates/ и prompts/
docs/maintainers/spec/project/github/  файлы, которые уходят в git проекта на GitHub в режиме project
docs/maintainers/spec/project/gitlab/  то же для GitLab
docs/maintainers/spec/project/local/   что меняется в режиме local: ничего в git
docs/maintainers/spec/machine/         файл машины, локальный конфиг, итог ah show config
```

## Язык

Исходник на английском: ключи, id, имена, docstring, реестры сообщений, `description` в JSON, YAML и JSON Schema. Docstring и описание - одна фраза о факте, без частных случаев. Короткие комментарии `#` к полям YAML допускаются на русском, в JSON комментариев нет ([ADR 0003](../adr/0003-workflow-format-and-runner.md)). Промпты, контракты шагов, правила, скиллы и шаблоны текстов - на русском. Без буквы "ё", " - " вместо длинного тире, кавычки прямые.

## Реестр сообщений

Текст для человека - отказ, причина ошибки, находка и вывод команды - лежит в `messages.env` в каталоге владельца кода. Реестр ядра - [src/core/messages.env](../../../src/core/messages.env), движка - `src/engine/messages.env`. Функцию `msg` каждому реестру дает читатель из [messages.py](../../../src/core/messages.py).

- Строка реестра - `MSG_<ключ>='<текст>'`. Ключ - `snake_case`, уникальный во всех реестрах репозитория. Подстановка только `%s`, знак процента - `%%`, апострофа и обратной косой черты в тексте нет.
- Код передает ключ и значения: `msg("release_missing", version)`. Одинаковый смысл берет один ключ.
- Ключ без вызова, вызов без ключа и текст в `raise` или `print` отклоняет гейт `text-registry`.
- Имя программы, команда в поле `fix` и строка из одних значений текстом не считаются.
- Проект тексты реестра не переопределяет. Тексты, которые комплект публикует целиком, - шаблоны в `templates/`.

## module.json

Поля - [module.schema.json](../../../src/core/schemas/module.schema.json), пример - [git/module.json](../../../src/modules/git/module.json). Событие и гейт в журнале и в `checks` получают имя `<владелец>/<имя>`.

- `by: extension` - действие реализует расширение. `by: module` - общий код модуля.
- `requires: [<модуль>.<действие>]` - действия других модулей, которые код модуля или расширения зовет через `core.api.call`. Импортов между модулями нет, подключение модуля сверяет проверка doctor `core/requires`.
- `commands` - команды `ah <модуль> <команда>`. Ключ - имя команды, `usage` начинается с него же, без `ah` и имени модуля: `"mcp add": {"usage": "mcp add <name>", ...}`. Код - [файл команды](#файл-команды) `cli/mcp_add.py` с функцией `run(command)`, `command` - `Command` из `core.api.cli` с аргументами как их набрали. Разбор по `usage` - `cli.parse(command)`. Модуль без команд `cli/` не заводит.
- Общее действие модуль объявляет, если оно ему нужно, вызывающий имени модуля не знает. Список - раздел "Общие действия" [system.md](../architecture/system.md). `detect` - условие в `extension.json`, у методологии - действие, его движок зовет перед запуском.
- `extensions.layers: merge` - список расширений складывается по слоям конфига. `ask` - вопрос `ah init` о выборе расширения. `labels` - метки, которые модуль вносит в поле `on` записей `checks`. `silent: true` у команды - при отказе она молчит с кодом 0.
- У расширений трекера `detect` нет: трекер задает человек ответом `ah init` или записью `tracker` в конфиге.
- Правила хуков отклоняют только по структурным полям события.
- Тип настройки: `string`, `int`, `bool`, `list[string]`, `map`, `enum[...]`. Секрет - `secret: true` и `env: <ИМЯ>`. Умолчание объявляет только владелец в `default`, у разделов ядра и движка - в схеме конфига. `layer: project` запрещает менять настройку в личном слое.

## extension.json

Поля - [extension.schema.json](../../../src/core/schemas/extension.schema.json), пример - [git.github](../../../src/modules/git/extensions/github/extension.json).

- `actions` перечисляет действия контракта модуля, которые расширение реализует. `settings`, `gates`, `hooks` и `events` - как в `module.json`.
- `tools` - внешние программы с закрепленной версией, `files` - файлы, которые расширение пишет в проект или пользователю, `presets` - пресеты `ah init` с гейтами расширения.
- Гейт с `run: settings.<имя>` берет команду из настройки, каталог запуска - из поля `cwd`: `"cwd": "settings.dir"`.
- `capabilities` - что расширение дает другим, ключи задает тип, который называет поле `capabilities` в `module.json`. `procedures` - процедуры методологии.

## Проверка doctor

Проверка - файл `doctor/<имя>.py` в каталоге кода владельца: `src/core/`, `src/engine/`, `modules/<m>/`, подпакет `<m>_<e>/` встроенного расширения, каталог своего расширения, workflow или этапа. Объявлять ее нигде не нужно, ядро находит файлы само.

- Id - `<владелец>/<имя>`, подчеркивание в имени файла заменяется дефисом: `src/core/doctor/gate_tools.py` - `core/gate-tools`.
- Docstring файла - описание: что верно, когда находок нет.
- Функция `check` возвращает список или итератор `Finding`. Проверка ядра и движка получает действующий конфиг: `check(config)`. У остальных `check()` без аргументов, конфиг они читают через `core.api.config`.
- Исключение и ответ другой формы дают одну находку с id проверки, остальные проверки идут дальше.
- При испорченном конфиге идут только проверки ядра и движка, в файле которых стоит `NEEDS_VALID_CONFIG = False`.
- Общий код нескольких проверок лежит вне `doctor/`. Файл с подчеркиванием в начале имени проверкой не считается.
- Проверка без кода - заготовка: docstring и `raise NotImplementedError` в `check`.

## Файл команды

Команда `ah` - файл `cli/<команда>.py` в каталоге владельца: `src/core/`, `src/engine/` или `src/modules/<m>/`. Имя файла - команда без слова, которое называет владельца, пробел и дефис заменяются подчеркиванием: `ah gate` - `core/cli/gate.py`, `ah workflow requirement defer` - `engine/cli/requirement_defer.py`, `ah tools mcp add` - `modules/tools/cli/mcp_add.py`.

- Объявление - в `commands.json` части или `module.json` модуля. Команда без файла и файл без объявления - неисправный выпуск. Файл с `_` в начале имени командой не считается.
- Точка входа - `run`: у ядра и движка она получает `Invocation` с разобранными аргументами, у модуля - `Command`. Возвращает код выхода. Docstring файла - имя команды и что она делает.
- Файл команды тонкий: разобрать аргументы, позвать службу, напечатать, вернуть код. Правила и данные - в пакете своей темы.
- Служба - любой код вне `cli/`: `cli` она не импортирует, `argv` не читает, отказывает исключением `Refusal`. Вопрос человеку она получает функцией от вызывающего, как `set_up` в `src/core/install/setup.py`.
- Файл команды импортирует только загрузчик, `ah version` и `ah install` - лаунчер. Общее для команд ядра и движка - в `src/core/cli/console/`, для модулей - в `core.api.cli`, общая работа двух команд - в службе.

## Типы

- Типы пакета лежат в `types.py` в его корне: `core/api/types.py`, `engine/api/types.py`, `modules/<m>/types.py`, `modules/<m>/extensions/<e>/<m>_<e>/types.py`, `workflows/<w>/types.py`. Функции - в модулях пакета, `core/api/<тема>.py` и `engine/api/<тема>.py`.
- Весь код встроенного расширения, включая `gates/`, `hooks/` и `doctor/`, - подпакет `<m>_<e>` в каталоге расширения, дефис заменяется подчеркиванием: `modules/agents/extensions/claude-code/agents_claude_code/`. Пути `run` гейтов расширения идут от его каталога: `cicd_gitlab_ci/gates/ci_shell.py`. Имя подпакета уникально среди имен верхнего уровня, поэтому mypy проверяет `src/` одним вызовом.
- Файл гейта на Python экспортирует функцию `gate`, правило хука - файл `hooks/<имя>.py` с функцией `rule`, дефис в имени заменяется подчеркиванием. Сигнатуры - `Gate` в `core/api/types.py` и `HookRule` в `engine/api/types.py`. Каталог кода владельца: у движка `engine/`, у модуля `modules/<m>/`, у встроенного расширения подпакет `<m>_<e>/`, у своего расширения, workflow и этапа - их каталог. Правило хука своего расширения - файл Python при любом языке его `run`, движок загружает его в своем процессе.
- Каталог `<w>` и `<s>` в `src/workflows/` - имя workflow и этапа, дефис заменяется подчеркиванием: `workflows/issue_dev/`, `stages/back_merge/`. Имя в `workflow.yaml`, конфиге, id гейтов и событий - с дефисом. В проекте каталог может быть и с дефисом.
- Общий код workflow лежит в корне его каталога. Гейты, правила и проверки workflow и его этапов импортируют его относительно: `from ..messages import msg`, из этапа - `from ....messages import msg`. Полное имя пакета дает загрузчик ядра, в коде его нет: копия workflow в проекте получает свое.
- Имя верхнего уровня и метод, которыми пользуется только свой файл, начинаются с `_`. Без `_` - то, что зовут другие файлы, тип результата публичной функции и то, что ядро находит по объявлению: `check`, `run` файла команды, действия, гейты, типы `types.py` и `api/`. Члены класса с `_` в имени второй раз не помечаются.
- Внутри подпакета импорты относительные, снаружи - `core.api`, `engine.api` и `modules.<m>.types`. По имени подпакет импортирует только загрузчик ядра: по пути файла, без каталога расширения в `sys.path`. Тесты расширения получают код через загрузчик ядра.
- `src/core/api/` и `src/engine/api/` - то, что модулям и коду workflow разрешено импортировать. Ядро не импортирует движок, движок не импортирует модули.
- Вход и выход действий - `TypedDict`. Интерфейс расширения - `Protocol` с методом на каждое действие `by: extension` в `types.py` модуля: метод принимает тип `in` и возвращает `ActionResult[<тип out>]`. Необязательное действие - отдельный `Protocol`. Модуль без действий `by: extension` `Protocol` не объявляет.
- Свое расширение с кодом получает тот же вход JSON через stdin и отдает выход JSON через stdout. Конверт - `ActionResult` из `core/api/types.py`.
- Набор полей, который зависит от значения другого поля, - объединение `TypedDict` с тегом `Literal` (`status`, `kind`, `event`, `decision`, `on`, `op`), как `oneOf` и `if`/`then` в JSON Schema. Поля `NotRequired` - только для действительно необязательного.
- Структура внутри типа - свой `TypedDict`, а не `dict[str, str]` с перечнем ключей в комментарии.
- Общие типы объявлены один раз и импортируются, а не повторяются: `Finding`, `GateResult`, `ActionResult`, `Empty`, `Severity` - в `core/api/types.py`, `Event`, `StepReport`, `HookIn` - в `engine/api/types.py`, `CommitFields` - в `modules/git/types.py`, `Server` - в `modules/tools/types.py`. Модуль, который отдает чужую форму, объявляет ее `map`.

## Workflow

Workflow состоит из этапов, этап - из шагов ([ADR 0003](../adr/0003-workflow-format-and-runner.md)). Поля `workflow.yaml` - `src/engine/schemas/workflow.schema.json`, поля `stage.yaml` - `src/engine/schemas/stage.schema.json`.

- Файл workflow не называет другой workflow, файл этапа - другой этап и корень `.stages`. Проверяет тест границ.
- То, что один этап передает другому, - данные раздела `data`: этап называет их в `reads` и `writes`. `with` места несет параметры запуска и места и предмет `accept`. У каждого имени данных есть и источник, и читатель.
- Имя данных - слово предметной области, без имени этапа, который его пишет: `plan`, `findings`, `approved-head`.
- Модуль базу задачи не читает: значение ему передает параметр шага. Имен данных нет в `src/core/` и `src/engine/`, проверяет тест границ.
- Id владельца этапа - `<workflow>.<этап>`: `issue-dev.review/round`. Гейт, промпт и событие одного этапа лежат у этапа, нескольких - у workflow.
- Место, где этап стоит дважды, получает свой `id` вида `<предмет>-<этап>`: `plan-accept`.
- Комментарий у места говорит, зачем оно и куда ведет возврат, у шага - чего не видно по полям.

Действия `<модуль>.<действие>` в `uses` должны существовать в `module.json` этого модуля.

Контракт шага агента - `stages/<этап>/contracts/<шаг>.md`, на него ссылается поле `report` шага: `issue-dev.fix/fix`. Разделы тела: "Цель", "Входы", "Вопросы человеку", "Как закончить".

- В шапке только `id` и `report`. Тело - текст задания агенту; раздел "Вопросы человеку" - только если шагу есть что спросить.
- `common` в `report` называет общие поля `step-report.schema.json`: `requirements`, `added`, `conflicts`, `commit`. Содержимое `commit` движок не разбирает: форму `CommitFields` (type, scope, breaking, summary, body) сверяет `git.commit`. Поле сдает шаг, который правит файлы: агент не коммитит и git на запись не трогает, коммит делает следующий шаг `git.commit`.
- Контракт шага, который оборачивает методологию, задает вход, отчет и запрет git на запись. Ее имен, шагов и файлов в нем нет.
- Приемка (`acceptance`) - только у шага в `stage.yaml`.

## Общие имена (не менять)

- События хуков: `session.start`, `prompt.submit`, `tool.before`, `tool.after`, `file.read`, `stop`, `subagent.start`, `subagent.stop`. Ответы хука: `allow`, `deny`, `context`, `continue` (раздел "Общие события хуков").
- Режимы ролей: `session`, `subagent`, `headless`.
- Статусы шага: `success`, `failure`, `error`, `pending`; состояние запуска `blocked`.
- Severity находки: `blocker`, `major`, `minor`, `info`.
