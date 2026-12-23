# Implementation Plan: ядро 2.0 без движка

**Branch**: `feat/279-core-without-engine` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

## Summary

Код `src/ah.py` и `src/core/` по объявлениям контракта: лаунчер, конфиг, загрузчик, doctor, установка, тексты проекта и гейты вне запуска. Команды CLI разделены по владельцам, CLI модуля лежит в его каталоге. Ядро не знает, что стоит над ним: движок - часть `src/engine/`, которую ядро грузит по объявлениям (#283). Workflow собран из этапов, этапы - из шагов. Код исполнителя, журнала и хуков - #280.

## Technical Context

**Language/Version**: Python, версия - [`src/kit.json`](../../src/kit.json)

**Primary Dependencies**: стандартная библиотека и PyYAML, версия закреплена в `pyproject.toml`

**Storage**: файлы `.ah/`, кеш и конфиг машины, состояние проекта `.ah/state/` и машины за контрактом `src/core/storage/`, адаптер - `sqlite3` стандартной библиотеки

**Testing**: `tests/core/` на своих тестовых модулях без `src/engine/`, `tests/engine/`, тест границ; `mypy --strict` по `src/`

**Target Platform**: `platforms` в `src/kit.json`

**Constraints**: [ADR 0001](../../docs/maintainers/adr/0001-parts-and-boundaries.md), [0011](../../docs/maintainers/adr/0011-workflow-customization.md), [0012](../../docs/maintainers/adr/0012-configuration-layers.md), [0016](../../docs/maintainers/adr/0016-cross-module-call.md); `ah agents hook` вне запуска быстрее 150 мс

**Scale/Scope**: участки `core` и `engine`, объявления модулей и workflow, которые называет граница; команды модулей `agents`, `cicd`, `git` и `tools`

## Constitution Check

- [x] **MVP и подтвержденная польза:** только то, что проверяют тесты ядра и называют объявления.
- [x] **Общие требования harness:** контракт меняется решением владельца только для разделения CLI, границы ядра, этапов workflow и запуска не только человеком, новых ADR нет, правятся действующие, 0014 удален.
- [x] **Принципы продукта:** ядро не называет продуктов, внешняя библиотека - за одной оберткой.

## Решения

| Вопрос | Решение | Почему |
| --- | --- | --- |
| Адреса выпуска | База `https://github.com/antnkretv/agent-harness/releases`, `mirror` ее заменяет. Архив - `<база>/download/v<версия>/agent-harness-<версия>.tar.gz`. Сумма и последняя версия - файл `agent-harness.sha256` строкой `sha256sum`: в `<база>/latest/download/` и рядом с архивом | Один файл с постоянным именем дает и версию, и сумму, API и токен не нужны, зеркало - копия дерева |
| `ah init` | Берет последний выпуск из кеша, без него скачивает. Настроенный проект исполняет выпуск из `lock.json` | Без сети повторная установка работает |
| Передача выпуску | Тот же процесс: лаунчер убирает свой `core` из `sys.modules` и ставит каталог выпуска первым в `sys.path` | Второй процесс удваивает время хука |
| Корень проекта | Каталог с `.git`, для рабочей копии git - основной клон | `.ah/` один на проект, в режиме `local` его в рабочей копии нет |
| Сверка со схемой | Свой валидатор ключевых слов, которые есть в `src/core/schemas/` | Готовые библиотеки JSON Schema 2020-12 тянут расширение на Rust |
| Типы действий и настроек | Сверка значения с `TypedDict` из `types.py` модуля | Второго описания формы нет |
| Нарушение слоя | `core.api.config` отказывает с `ConfigError`, doctor печатает находку | Так сказано в `types.py`, а doctor обязан показать причину |
| Ключи раздела с несколькими расширениями | `<модуль>.<расширение>.<настройка>`, у модуля с одним расширением - `<модуль>.<настройка>` | Так ключи названы в примере файла машины |
| Правка файла YAML | Замена участка текста по узлам разбора, комментарии остаются | Личный файл человек правит и сам |
| Код встроенного действия | `modules/<m>/steps/<действие>.py` и подпакет `<m>_<e>/__init__.py`, функция с именем действия через подчеркивание. Проверка doctor - `doctor/<имя>.py`, функция `check` | Контракт называет каталоги, но не функции |
| Список проверок doctor | Его нет: ядро берет файлы каталога `doctor/` владельца. Работает ли проверка ядра или движка при испорченном конфиге, говорит `NEEDS_VALID_CONFIG` в ее файле | Решение владельца: смена числа проверок не трогает код ядра. Описания из `doctor.json` никто не печатал, а имена повторял код |
| Имена команд | Префикс `workflow` стоит в самих именах `commands.json`, имя модуля ядро добавляет к `usage` из `module.json` | Объявление модуля не повторяет его имя, а чужой префикс в нем не напишешь |
| Код команды | Файл `cli/<команда>.py` владельца с функцией `run`, одинаково у ядра, движка и модуля. Поле `action` у команды модуля убрано | Решение владельца. То же правило, что у действий и проверок doctor, списка функций нет. Сломанный файл ломает одну команду, старт не грузит остальные |
| Имя файла команды | Команда без слова, которое называет владельца, пробел и дефис - подчеркивание: `engine/cli/run.py`, `core/cli/config_set.py` | Слово владельца уже сказано каталогом, у модулей его в объявлении и нет |
| Команда без файла, файл без объявления | Загрузчик объявлений отказывает, как при испорченном `commands.json` | Иначе команда молча пропала бы или осталась без справки |
| Правила и командная строка | Файл команды разбирает, зовет службу и печатает. Проверки `ah workflow run` - `src/engine/launch.py`, вопросы `ah init` служба получает функцией | Ту же проверку зовет `engine.api.workflows.start` (#280) |
| Аргументы команды модуля | Функция получает `Command` с аргументами как есть, разбор по `usage` - `cli.parse` по ее вызову | Решение владельца: новая форма аргумента не требует правки ядра |
| Общие функции CLI | `core/api/cli.py`: `parse`, `invoke`, `finish`, `write`, `sync`, `Refusal` и коды | Модуль импортирует только `core.api`. `invoke` сам отказывает на `error` и `pending` |
| Подключен ли модуль | Ядро сверяет до загрузки файла команды | Отказ одинаков у всех модулей и не зависит от их кода |
| Секрет в выводе модуля | Скрыт в ответе `invoke` и в `write` | Ответ действия печатают и обычным `print`, а текст модуль собирает и из аргументов |
| Имя модуля занято командой ядра | Отказ загрузчика, как при испорченном объявлении | Иначе команды модуля молча пропали бы |
| Вызов команды | `core/cli/__init__.py` находит владельца и зовет файл его команды, `core/cli/console/` - разбор аргументов и вывод для команд. `ah version` и `ah install` лаунчер исполняет сам теми же файлами своего пакета | Ядро, часть и модуль вызываются одним путем |
| Хранилище | Контракт `src/core/storage/contract.py`: группы, поток записей с метками, значения, длинные тексты. Адаптер выбран строкой в `src/core/storage/__init__.py` | Решение владельца: смена провайдера не трогает служб |
| Метки записи | Адаптер отбирает записи по меткам, что они значат - знает служба | Запуск задачи по ветке и последние запуски находятся без чтения всего журнала, а событий адаптер не знает |
| Удаление потока | Контракт удаляет поток вместе с текстами, которые держал только он | Иначе счет ссылок вела бы каждая служба |
| ORM | Не берем | SQLAlchemy добавляет к старту 232 мс, peewee 42 мс, `sqlite3` 3 мс при пределе хука 150 мс |
| Предупреждение об отложенной копии | Служба отдает его функции от вызывающего, печатает файл команды | Служба не печатает |
| `.gitignore` в `.ah/state/` и `.ah/export/` | Кладет движок при первой записи | Работает в обоих режимах и без правки файлов `ah init` |
| Артефакты запуска | Поле `artifact` у действия в `module.json` | Ссылку и номер дает выход шага, имен модулей движок не знает |
| Тексты для людей | Реестр `src/core/messages.env`, код берет текст функцией `msg` по ключу | Решение владельца |

Установки программ из `tools` расширений нет. Объявление называет только версию, адресов загрузки и сумм в контракте нет. По решению владельца контракт дополняет #281.

## Граница ядра

| Вопрос | Решение | Почему |
| --- | --- | --- |
| Как ядро находит движок | Список `parts` в `kit.json`, часть описана теми же файлами, что ядро | Новых форматов и имени движка в ядре нет |
| Откуда ядро знает гейты и настройки workflow | Функция `owners(registry, config)` в `owners.py` части отдает владельцев в форме `module.json` | Гейты, doctor, вопросы и умолчания обходит код, который уже работает для модулей |
| Разделы конфига движка | Схема части с тем же именем дополняет схему ядра | Умолчания и слои лежат там же, где раздел |
| События и правила хуков | Читает сам движок из сырых объявлений владельцев | Ядру они не нужны |
| Молчащая команда | Поле `silent` в `module.json`. При отказе лаунчер читает его из своего пакета | В обычном пути цены нет, выпуск в кеше не нужен |
| Быстрый путь `ah agents hook` | Ядро грузит объявление одного модуля и не читает конфиг до первого вызова действия | Команда стартует на каждое событие агента |
| `on` и `ci` | Одно поле меток. Метки объявляют владельцы, ядро сравнивает строки | Слов `ci` и id этапов в ядре нет |
| `git.base` | Настройка ядра `base` | База нужна диффу гейтов, а не только модулю `git` |
| Вопросы `ah init` о модулях | Поле `ask` в `module.json` | Ядро не перечисляет модули |
| Серверы, журналы, доставка событий | Общие действия `servers`, `logs`, `event`. Тип ответа лежит у того, кто зовет: `logs` и `event` - в `src/engine/api/types.py`, `servers` - в `src/modules/tools/types.py`, остальные модули отдают `map` | Имя модуля не нужно ни движку, ни `tools`, а форма сервера не нужна никому, кроме `tools` |
| Виды тестирования | Настройка `tests` workflow `issue-dev`, проверка - файл `doctor/tests.py` этого workflow | Флаг `--tests` и роль `tester` есть только у него |
| Адрес выпусков | Поле `releases` в `kit.json` | Код ядра не называет GitHub |

### Форма объявлений

Часть комплекта, `src/kit.json`:

```json
{"parts": ["engine"], "releases": "https://github.com/antnkretv/agent-harness/releases"}
```

`src/engine/schemas/config.schema.json` дополняет одноименную схему ядра, повтор ключа - отказ:

```json
{"properties": {"workflows": {"x-layer": "any"}, "roles": {}, "engine": {}}}
```

Владельцы части, `src/engine/owners.py`. Ядро видит только `Owner`, слов workflow в нем нет:

```python
def owners(registry: Registry, config: Mapping[str, Any]) -> Iterator[Owner]:
    # labels - метки для on, always - гейты без записи в checks, config - настройки с умолчанием, слоем и вопросом
    yield Owner("issue-dev", "workflow", directory, lambda: {
        "gates": {}, "labels": [], "always": [],
        "config": {"workflows.issue-dev.inputs.rounds": {"type": "string", "default": "5", "layer": "project"}}})
    yield Owner("issue-dev.verify", "stage", directory / "stages/verify", lambda: {
        "gates": {}, "labels": ["verify", "verify.verify"], "config": {},
        "always": ["issue-dev/requirements-reported", "issue-dev.verify/definition-of-done"]}, parent=workflow)
```

- `config` - слитый конфиг: места и шаги, которые вставил проект, тоже дают метки и приемку.
- Метка - id места: гейт идет на каждом шаге места, у которого `checks` в приемке. `<место>.<шаг>` сужает ее до шага.
- Объявление владельца - функция: разбор всех workflow занимает 0,2 с, а нужен он не каждой команде. Негодный файл отказывает при первом чтении объявления.
- Путь настройки в `config` начинается с `<раздел>.<владелец>`: по нему ядро читает только нужных владельцев.

Остальные файлы части:

- `commands.json` - раздел команд с заголовком справки `title`. Команду исполняет файл `cli/<команда>.py` без слова части в имени: `ah workflow run` - `run(invocation)` в `cli/run.py`.
- `doctor/<имя>.py` - функция `check(config)`. Ядро уже прочитало конфиг, поэтому проверка части получает его готовым, а проверка модуля вызывается без аргументов.
- Незнакомый ключ в `module.json`, `extension.json` и в гейте отклоняет схема части (`additionalProperties: false` в `src/engine/schemas/`). Без частей ядро такой ключ пропускает, поэтому модули с правилами хуков работают на выпуске без движка.

`src/modules/agents/module.json`:

```json
{
  "extensions": {"min": 1, "layers": "merge"},
  "ask": "Agent extension",
  "commands": {
    "hook": {"usage": "hook <agent> <event>", "silent": true, "description": "Handle an agent hook"},
    "add": {"usage": "add <name>", "description": "Add an agent extension to the local config"}
  }
}
```

`src/modules/cicd/module.json` вносит метку, `stack.node` называет каталог запуска:

```json
{"labels": ["ci"]}
{"gates": {"test": {"run": "settings.test", "cwd": "settings.dir", "format": "junit"}}}
```

Конфиг проекта:

```yaml
base: develop
checks:
  stack.node/test: {}              # без on - на итоговом шаге
  security.gitleaks/secrets: {on: [implement, ci]}
workflows:
  issue-dev:
    inputs: {rounds: "5"}
    settings:
      tests: {e2e: {run: npm run e2e, format: junit}}
notify:
  engine/run.blocked: [change-comment]
```

Вход в `src/workflows/issue_dev/workflow.yaml`:

```yaml
inputs:
  rounds: {type: string, default: "5", layer: project}
```

Шаг ожидания того, что знает только git-хостинг, - `action` вместо `event`. Опрос ведет движок, поэтому действие `git` остается обычным чтением, а срок и условие описывает шаг:

```yaml
uses: wait
with: {action: git.get-change, input: {number: 7}, if: "${{ .last.output.state == \"merged\" }}", deadline: 14d}
```

Вызовы:

```python
core.api.gates.run(on="ci")                       # модуль отбирает гейты своей меткой
core.api.call_each("servers", {})                 # общее действие у каждого, кто его объявил
engine.api.workflows.start("issue-dev", inputs, stage="review", source="ci:123", attended=False)
```

### Молчание `ah agents hook`

1. Лаунчер исполняет команду как обычно. Пометку он не читает, пока нет отказа.
2. При любом отказе - нет выпуска, библиотеки, проекта, ошибка кода - лаунчер берет первое слово команды, сверяет его с формой имени модуля и читает `modules/<слово>/module.json` из своего пакета. Нашел `silent` у этой команды - код 0 без вывода.
3. Ядро грузит объявление одного модуля и файл одной его команды. Подключен ли модуль, сверяет первый вызов действия.
4. `hook` спрашивает `engine.api`, есть ли запуск в этом каталоге. Нет запуска и событие не `prompt.submit` - выход. Конфиг при этом не прочитан.

### Доработка по ревью

- `issue-dev` ждет вердикта в своем запуске. При `review: ci` вердикт пишет другое задание, поэтому шаг ожидания спрашивает действие `git` при каждом `ah workflow next`, а не ждет события в своей базе. Границу круга - последний отзыв до установки метки `run-review` - сессия и задание CI берут с git-хостинга одним и тем же шагом.
- Так же шаг ожидания мержа узнает о мерже.
- Задачу, которую начал CI, разработчик продолжает командой `ah workflow run issue-dev --issue <ключ>`: `start` и `publish` находят ветку и PR, требования собираются заново.
- На открытом PR человек пишет замечания отзывом.

## Workflow, этапы и шаги

Три уровня. **Workflow** - самодостаточный процесс с версией, входами, выходами и общими данными этапов, знает свои этапы и их порядок. **Этап** - его часть со своими входами, данными, которые он читает и пишет, и шагами, не знает ни соседей, ни порядка. **Шаг** - атомарное действие. Движок исполняет все три и ни одного имени workflow или этапа не знает.

```text
src/workflows/issue_dev/  # имя workflow - issue-dev, в каталоге дефис - подчеркивание
├── workflow.yaml        # версия, входы, выходы, настройки, данные этапов, общие гейты, порядок
├── gates/               # гейты нескольких этапов: requirements_traced.py и другие
├── prompts/             # промпты нескольких этапов: reuse.md, self-check.md и другие
├── templates/           # summary.md - итог сессии человеку
├── doctor/tests.py      # проверка видов тестирования
├── types.py             # типы
├── messages.py          # msg() над messages.env
├── messages.env         # тексты для людей
└── stages/
    └── review/
        ├── stage.yaml   # входы, reads и writes, свои гейты, события, шаги
        ├── contracts/   # контракты шагов: round.md
        ├── prompts/     # промпты только этого этапа: code.md
        ├── templates/
        └── gates/verdict_approved.py
```

Так же лежат этапы в `.ah/workflows/<workflow>/` проекта.

| Workflow | Этапы |
| --- | --- |
| `issue-dev` | `start`, `plan`, `accept`, `implement`, `publish`, `review`, `fix`, `verify`, `ready`, `finish` |
| `release` | `cut`, `prerelease`, `checks`, `merge`, `deploy`, `back-merge`, `finished`, `failed` |
| `diagnose` | `select`, `triage`, `diagnose`, `record` |
| `reply` | `answer`, `post` |

### Решения по workflow

| Вопрос | Решение | Почему |
| --- | --- | --- |
| Место и этап | Запись `stages` в `workflow.yaml` - место: свой `id` и имя этапа `stage`, если оно другое. Этап в нескольких местах не дает своего имени ни одному | `accept` стоит дважды, а журнал, лимиты и конфиг различают места. `--skip accept` однозначен: это оба места |
| Id владельца | `<workflow>.<этап>` по папке: `issue-dev.review/round`, `issue-dev.verify/definition-of-done`. Общее для этапов - у workflow: `issue-dev/requirements-traced` | Та же форма, что у расширений, в `<владелец>/<имя>` ядро не меняется. От места id не зависит: контракт и гейт у этапа одни |
| Данные между этапами | В базе задачи по имени. `data` в `workflow.yaml` объявляет имена и типы, `reads` и `writes` в `stage.yaml` - что этап читает и пишет. Действует последняя запись, `null` - значения нет | Этап не знает, кто записал значение: встроенный план заменяют методология и этап проекта |
| Запись данных | `writes` считаются в конце этапа, и при `failure` тоже, из результатов шагов по id и значений на входе в этап. Лежат в событии конца этапа: `engine/stage.finished` или `engine/stage.failed` | Обрыв не оставляет половины данных, новых таблиц нет |
| Источник обязательных данных | До первого шага движок проходит все пути к месту: порядок, переходы, `if`, `--skip`, `enabled: false`, вставки. Условие места в счет: тот же признак или `.data.<имя> != null` | Отказ называет место и данные до начала работы |
| Что остается в `with` | Параметры запуска и места, предмет `accept`, признак `accepted` у `publish` | Один факт не идет двумя путями |
| Доступ из кода | `engine.api.data.read` и `write`, имена - из объявлений этапа. `journal.read` отдает события запуска и своего места | Модуль базу не читает, гейт объявления не обойдет |
| Требования | Отдельный механизм движка, не раздел `data` | Их меняют отчеты внутри захода и команды человека вне этапа, а данные появляются в конце этапа |
| Что видят выражения | `stage.yaml`: `.inputs`, `.data`, `.steps`, `.last`, `.settings`, `.workflow`, `.run`. `workflow.yaml`: `.inputs`, `.data`, `.stages`, `.settings`, `.workflow`, `.run`; у `.stages.<место>` одно поле `outcome`. Типы - `StageExprContext` и `WorkflowExprContext` | `.stages` в этапе, `.steps` в workflow и неизвестный корень - ошибка до первого шага |
| `null` в выражениях | Путь через `null` дает `null`, `==` и `!=` сравнивают его как значение, в условии он ложь, остальное - ошибка. `&&`, `\|\|` и `?:` ленивы | Первый заход и пропущенное место описывают условием, а не догадкой исполнителя |
| Текст задачи | Данные `task` с `kind: task`: движок кладет их в контекст шага и на вход гейтов. Начальное значение - вход `text`, текст трекера пишет `start` | Движок не знает ни трекера, ни имени данных |
| План в разработке | Данные `plan` - текст плана. Кто его строит, называет вход workflow `plan`, у этапов это вход `planner` | Два смысла - два имени |
| Причина падения | Данные с `kind: failure`: место, шаг и причина последнего падения, пишет движок. Шаг - последний со статусом `failure` за заход, обработка после него причину не меняет | `release.failed` называет упавший шаг, а не уборку после него |
| Тип входа | `string`, `boolean`, `integer`, у этапа еще `map` и `list`. Значение и умолчание сверяются с типом, текст флага и события приводится к числу или булеву | Номер PR и счетчик доходят до события числом |
| Сочетание входов | Поле `expects` входа: значение - образцы других входов, у этапа и данных из `reads`. Действует и при `--stage`. `release` требует для отката версию и окружение, а `-rc.N` вне отката отклоняет | Отказ до первого шага и без имени workflow в движке |
| Повторный заход | Место видит последние результаты своих шагов, пропуск по `if` прежний результат не стирает | `implement` помнит голову до правок человека |
| Конец этапа | `next: end` - `success`, `next: fail` - `failure` с причиной. `failure` шага без `onFailure` - `failure` этапа, `error` - `blocked` | Отказ человека и сорванный деплой - тот же статус, что вердикт "изменить" |
| Конец workflow | То же на уровне мест: `end` и `fail`. Пропущенное место ведет на свой `next` | После `review` идет `verify`, шел круг или нет |
| Пропущенный шаг | Его `next` и `onFailure` не действуют, идет следующий шаг файла | Шаг с ложным `if` не выбирает путь |
| Вставки проекта | Переход к X входит через `before.X`. Успех X идет через `after.X` к переходу X, падение и пропуск X их минуют. Для мест и шагов одно правило | Порядок виден в `ah workflow show`, вставка не обходится переходом |
| Пределы | Предел мест - `maxIterations` в `workflow.yaml`: `rounds` у `review` и `fix`, `replies` у `plan`, `implement` и обоих мест `accept`. Счет шагов - в пределах одного захода на место | Предел круга написан один раз на место, а не у каждого шага |
| Приемка человеком | Этап `accept` показывает предмет и ждет ответа. Согласие - `success`, замечания - `failure` и данные `feedback`. `onFailure` ведет в этап, который сделал работу | Что принимают и кто правит, знает только `workflow.yaml` |
| Правки человека | `plan` и `implement` читают `feedback` и закрывают их: `writes: {feedback: null}`. Согласие тоже дает `null`, поэтому к каждому приходят свои замечания и один раз. `implement` ведет их шагом `revise`, упрощение и коммит при этом не повторяет | Разбор замечаний и гейт `issue-dev/feedback-resolved` у того, кто правит |
| Squash | Этап `publish`: `wrap-up` проводит проверяющих по диффу правок человека, `git.squash` дает один коммит. Без приемки и при открытом PR squash нет | Здесь ветка готова к PR, а этап знает, была ли приемка |
| Без плана | Требования собирает шаг `requirements` этапа `implement`, если текста плана и замечаний нет | `verify` и гейты требований работают так же |
| Повторный сбор требований | Номер неизменен. Отчет правит требование по номеру и добавляет новые, пропавшее остается, отложить и снять может только человек | Замечания к плану и исправленная задача не стирают решений человека |
| Правка задачи во время запуска | `verify` перечитывает задачу, сравнивает с данными `task` и пишет в `task-edit`, кто правил. `onFailure` места - список переходов по этим данным: оба ведут в `start`, после правки человеком - со сбросом счета заходов. Другое падение кончает запуск | Новый текст проходит обычный порядок, третья правка человека не дает `blocked` |
| Мерж агентом | `finish` читает `head` и `approved-head`, агент мержит, если они равны или ревью не было | Голову после ревью смотрит человек |
| Пропуск | `--skip <имя>[,<имя>]`: место или этап во всех местах. Можно только `optional`: `plan`, оба `accept`, `review`. Умолчание проекта - `enabled: false` | Обязательные данные остальных мест нужны дальше |
| Кто начинает запуск | Кто угодно и с любыми флагами: аргументом `ah workflow run` или сообщением со скиллом запуска. Пометок "только человек" у входов нет | Решение владельца. Запрет держал бы только промпт: хуки текст команд не разбирают ([ADR 0006](../../docs/maintainers/adr/0006-human-in-the-loop.md)) |
| Источник флага | К `InputsSource` добавлено `session` - сообщение со скиллом не от человека. У `sources` есть ключи `stage` и `skip`, входа с таким именем у workflow не бывает: схема его отклоняет | Без `session` сообщение другой сессии стояло бы в журнале как слова человека, а его значение перекрывало бы аргумент |
| Флаг задан по-разному | `message`, `shell`, `session`, `config` - действует первый из них | Агент не меняет условия человека. Сообщение другой сессии не сильнее аргумента: в аргументе могут быть более поздние слова человека |
| Запуск без человека | `if: ${{ .run.attended }}` у мест `accept`, в журнале - `engine/stage.skipped` | Отдельного признака формату не нужно |
| Один этап | `--stage <место>`: флаги - входы этапа и данные из его `reads`. Остальные входы берутся из `with` места и умолчаний, остальные данные - из прошлого запуска задачи в той же базе и входов workflow; назвал флаг хоть одни данные - прошлые не берутся, и `expects` их не считает. Обязательное без значения - отказ до первого шага. Переходов между местами нет, запуск кончается статусом этапа | Круг ревью и деплой в CI |
| Методология | Шаг с `with.procedure` оборачивает чужой процесс: раздел ["Методология"](#методология) | Конвейер на уровень выше |
| Событие вместо вызова | `diagnose` и `release` заводят задачу и бросают `fix.requested`. Строка `triggers` с `on: event` запускает workflow, который назвал проект | Workflow не знают друг друга |
| Код workflow | Каталог - имя workflow с подчеркиванием вместо дефиса, общий код лежит в его корне. Файлы `gates/`, `doctor/`, `hooks/` грузятся по пути, загрузчик дает корню имя пакета, импорты относительные | Раскладка та же, что у модуля, копия в проекте работает без правок |
| Файл гейта | Гейт этапа - `stages/<этап>/gates/`, гейт нескольких этапов - `gates/` workflow | Этап лежит в одной папке |

### Схема `workflow.yaml`

`src/engine/schemas/workflow.schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "urn:agent-harness:schema:workflow",
  "title": "workflow.yaml",
  "description": "Workflow: version, inputs, settings, the data its stages share and their order.",
  "type": "object",
  "required": ["name", "version", "stages"],
  "additionalProperties": false,
  "properties": {
    "name": {
      "$ref": "urn:agent-harness:schema:stage#/$defs/id",
      "not": {"const": "registry"},
      "description": "Workflow name, the argument of ah workflow run; registry is taken by the skill ah-registry."
    },
    "version": {
      "type": "integer",
      "minimum": 1,
      "description": "Version of the public contract: inputs, outputs, names of data, ids of places, steps, gates and events. Grows when a config, a trigger or a copy made for the previous version may stop working."
    },
    "description": {"type": "string"},
    "inputs": {
      "type": "object",
      "description": "Inputs set by whoever starts the run: with command flags, a message with the run skill or module code; defaults come from workflows.<name>.inputs in the config.",
      "propertyNames": {"$ref": "urn:agent-harness:schema:stage#/$defs/id", "not": {"enum": ["stage", "skip"]}},
      "additionalProperties": {"$ref": "#/$defs/input"}
    },
    "outputs": {
      "type": "object",
      "description": "Result of the run, the data of engine/run.finished; a run of one place has none.",
      "propertyNames": {"pattern": "^[a-z][a-zA-Z0-9]*$"},
      "additionalProperties": {"$ref": "urn:agent-harness:schema:stage#/$defs/expr"}
    },
    "settings": {
      "$ref": "urn:agent-harness:schema:module#/$defs/settings",
      "description": "Workflow settings with defaults; the project sets them in workflows.<name>.settings, expressions read .workflow.settings.<name>."
    },
    "data": {
      "$ref": "#/$defs/data",
      "description": "Data the stages share by name. A stage takes what its reads name and gives what its writes name; nothing else passes between stages. The engine keeps the values in the task database, checks their types and does not know what they mean."
    },
    "gates": {
      "$ref": "urn:agent-harness:schema:module#/$defs/gates",
      "description": "Acceptance gates shared by stages, with id <workflow>/<name>; they work without a checks entry."
    },
    "events": {"$ref": "urn:agent-harness:schema:module#/$defs/events", "description": "Event types with id <workflow>/<name>."},
    "hooks": {"$ref": "urn:agent-harness:schema:module#/$defs/hooks", "description": "Agent hook rules active within a run of the workflow."},
    "stages": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/place"}}
  },
  "$defs": {
    "data": {
      "type": "object",
      "propertyNames": {"$ref": "urn:agent-harness:schema:stage#/$defs/id", "not": {"enum": ["stage", "skip"]}},
      "additionalProperties": {
        "type": "object",
        "required": ["type"],
        "additionalProperties": false,
        "properties": {
          "type": {
            "type": "string",
            "description": "Short notation as in events: string, int, bool, list, map, list[string], enum[a, b] or the name of a type from types.py of the workflow or from the API of a part."
          },
          "description": {"type": "string"},
          "input": {
            "$ref": "urn:agent-harness:schema:stage#/$defs/id",
            "description": "Workflow input whose value the run starts with; an empty string is no value."
          },
          "kind": {
            "enum": ["task", "failure"],
            "description": "What the engine itself does with the value. task: the text of the task, given to the step context and to gates. failure: the last failed place with its step and reason, written by the engine as StageFailure. One name per kind."
          }
        }
      }
    },
    "input": {
      "oneOf": [
        {"enum": ["string", "boolean", "integer"], "description": "Short form: the type only."},
        {
          "type": "object",
          "required": ["type"],
          "additionalProperties": false,
          "properties": {
            "type": {"enum": ["string", "boolean", "integer"]},
            "default": {"type": ["string", "boolean", "integer"]},
            "enum": {"type": "array", "items": {"type": "string"}, "description": "Allowed values; others are refused before the first step."},
            "pattern": {"type": "string"},
            "description": {"type": "string"},
            "layer": {"const": "project", "description": "In the project install mode only .ah/config.yaml sets the default."},
            "needs": {
              "type": "object",
              "additionalProperties": {"type": "string"},
              "description": "Maps an input value to the module it requires; a missing module fails ah workflow run before the first step."
            },
            "expects": {
              "$ref": "#/$defs/expects",
              "description": "Maps a value of a string input to patterns other inputs must match with it; a mismatch is refused before the first step."
            }
          }
        }
      ]
    },
    "expects": {"type": "object", "additionalProperties": {"type": "object", "additionalProperties": {"type": "string"}}},
    "place": {
      "type": "object",
      "required": ["id"],
      "additionalProperties": false,
      "description": "Place of a stage in the order of the workflow.",
      "properties": {
        "id": {
          "$ref": "urn:agent-harness:schema:stage#/$defs/id",
          "not": {"enum": ["end", "fail"]},
          "description": "Place name, a public contract: transitions, the journal, labels, config and --stage refer to it."
        },
        "stage": {
          "$ref": "urn:agent-harness:schema:stage#/$defs/id",
          "description": "Directory stages/<name>; defaults to id. A stage that stands in several places gives its name to none of them."
        },
        "optional": {
          "type": "boolean",
          "default": false,
          "description": "The place may be turned off with --skip or enabled: false in the config; a run where another place requires the data only it writes is refused before the first step."
        },
        "if": {
          "$ref": "urn:agent-harness:schema:stage#/$defs/expr",
          "description": "When false, the place is skipped and the run goes to its next. A skipped step of stage.yaml differs: its next does not act and the next step in the list goes."
        },
        "with": {
          "type": "object",
          "description": "Stage inputs, checked against stage.yaml before the first step; null gives the default of the input and is refused for an input without one."
        },
        "maxIterations": {
          "oneOf": [{"type": "integer", "minimum": 1}, {"$ref": "urn:agent-harness:schema:stage#/$defs/expr"}],
          "description": "How many times a run may enter the place; defaults to engine.limits.maxIterations."
        },
        "onFailure": {
          "oneOf": [
            {"type": "string", "pattern": "^[a-z][a-z0-9-]*$"},
            {
              "type": "array",
              "minItems": 1,
              "items": {
                "type": "object",
                "required": ["next"],
                "additionalProperties": false,
                "properties": {
                  "if": {
                    "$ref": "urn:agent-harness:schema:stage#/$defs/expr",
                    "description": "Condition on the data after the writes of the failed stage; without it the entry always matches."
                  },
                  "next": {"type": "string", "pattern": "^[a-z][a-z0-9-]*$"},
                  "resetIterations": {
                    "type": "boolean",
                    "default": false,
                    "description": "The visits to places are counted anew from this transition; for a return a human asked for."
                  }
                }
              }
            }
          ],
          "description": "Place to go to on failure, or conditional transitions: the first match wins. Without it or without a match the run fails."
        },
        "next": {
          "type": "string",
          "pattern": "^[a-z][a-z0-9-]*$",
          "description": "Next place, end or fail: end finishes the run, fail ends it as failed. A skipped place goes there too; defaults to the next place in the list."
        }
      }
    }
  }
}
```

### Схема `stage.yaml`

`src/engine/schemas/stage.schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "urn:agent-harness:schema:stage",
  "title": "stage.yaml",
  "description": "Stage of one workflow: inputs, data it reads and writes and steps the engine runs in order. It knows neither its place in the workflow nor other stages.",
  "type": "object",
  "required": ["description", "steps"],
  "additionalProperties": false,
  "properties": {
    "description": {"type": "string"},
    "inputs": {
      "type": "object",
      "description": "Parameters of the run and of the place; workflow.yaml passes them in with. An input without a default is required; null is no value.",
      "propertyNames": {"$ref": "#/$defs/id"},
      "additionalProperties": {"$ref": "#/$defs/input"}
    },
    "reads": {
      "type": "object",
      "description": "Data of the workflow the stage takes, read as .data.<name>; who wrote them it does not know. required: an earlier place always gives a value. optional: null when there is none.",
      "propertyNames": {"$ref": "#/$defs/id"},
      "additionalProperties": {"enum": ["required", "optional"]}
    },
    "writes": {
      "type": "object",
      "description": "Data of the workflow the stage gives. The values are computed when the stage ends with success or failure and are stored in one event with its end. null instead of an expression: the value comes from the code of a step through engine.api.data.write, and without one the name has no value any more.",
      "propertyNames": {"$ref": "#/$defs/id"},
      "additionalProperties": {"oneOf": [{"$ref": "#/$defs/expr"}, {"type": "null"}]}
    },
    "gates": {
      "$ref": "urn:agent-harness:schema:module#/$defs/gates",
      "description": "Acceptance gates with id <workflow>.<stage>/<name>; they work without a checks entry."
    },
    "events": {"$ref": "urn:agent-harness:schema:module#/$defs/events", "description": "Event types with id <workflow>.<stage>/<name>."},
    "hooks": {"$ref": "urn:agent-harness:schema:module#/$defs/hooks", "description": "Agent hook rules active while the stage runs."},
    "steps": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/step"}}
  },
  "$defs": {
    "id": {"type": "string", "pattern": "^[a-z][a-z0-9-]*$"},
    "expr": {
      "type": "string",
      "pattern": "^\\$\\{\\{.+\\}\\}$",
      "description": "Expression; the root type is StageExprContext in stage.yaml and WorkflowExprContext in workflow.yaml, both in engine/api/types.py. A path through null gives null, null equals only null and counts as false in a condition; any other operator or function on null is an error."
    },
    "duration": {"type": "string", "pattern": "^\\d+(s|m|h|d)$"},
    "input": {
      "type": "object",
      "required": ["type"],
      "additionalProperties": false,
      "properties": {
        "type": {"enum": ["string", "boolean", "integer", "map", "list"]},
        "default": {"type": ["string", "boolean", "integer", "object", "array"]},
        "enum": {"type": "array", "items": {"type": "string"}, "description": "Allowed values; others are refused before the first step."},
        "pattern": {"type": "string"},
        "description": {"type": "string"},
        "expects": {
          "$ref": "urn:agent-harness:schema:workflow#/$defs/expects",
          "description": "Maps a value of a string input to patterns other inputs and data of the stage must match with it; a mismatch is refused before the first step of the stage."
        }
      }
    },
    "uses": {
      "type": "string",
      "pattern": "^(shell|gate|agent|emit|wait|[a-z][a-z0-9-]*\\.[a-z][a-z0-9-]*)$",
      "description": "Built-in action or <module>.<action>."
    },
    "step": {
      "type": "object",
      "required": ["id"],
      "additionalProperties": false,
      "properties": {
        "id": {
          "$ref": "#/$defs/id",
          "description": "Step name, a public contract: transitions, inserts and labels refer to it.",
          "not": {"enum": ["end", "fail"]}
        },
        "uses": {"$ref": "#/$defs/uses"},
        "with": {
          "type": "object",
          "description": "Action parameters, checked against the action schema before the first step; null means the parameter is not given."
        },
        "report": {
          "type": "string",
          "pattern": "^[a-z][a-z0-9-]*(\\.[a-z][a-z0-9-]*)?/[a-z][a-z0-9-]*$",
          "description": "Step contract <workflow>.<stage>/<name>, the file contracts/<name>.md of the stage with a YAML header; agent steps only."
        },
        "acceptance": {
          "type": "array",
          "items": {
            "oneOf": [
              {"type": "string", "pattern": "^(checks|[a-z][a-z0-9.-]*/[a-z][a-z0-9-]*)$"},
              {
                "type": "object",
                "required": ["gate"],
                "additionalProperties": false,
                "description": "Acceptance gate with a condition and parameters.",
                "properties": {
                  "gate": {"type": "string", "pattern": "^[a-z][a-z0-9.-]*/[a-z][a-z0-9-]*$"},
                  "if": {"$ref": "#/$defs/expr", "description": "The gate joins acceptance only when the condition is true."},
                  "params": {"type": "object", "description": "Parameters checked by the gate params schema."}
                }
              }
            ]
          },
          "description": "Gates that accept the step report; checks means the gates the config assigns to this stage or step via on."
        },
        "if": {
          "$ref": "#/$defs/expr",
          "description": "When false, the step is skipped: its next and onFailure do not act and the next step in the list goes. A skipped place of workflow.yaml differs: the run goes to its next."
        },
        "timeout": {"$ref": "#/$defs/duration"},
        "retry": {"type": "integer", "minimum": 0, "default": 0, "description": "Retries on error status, then blocked."},
        "onFailure": {
          "$ref": "#/$defs/id",
          "description": "Step to go to on failure status; without it the stage fails. The reason of a failed stage is the last step with failure status in the visit, steps that succeed after it do not replace it."
        },
        "next": {
          "type": "string",
          "pattern": "^[a-z][a-z0-9-]*$",
          "description": "Next step, end or fail: end finishes the stage, fail ends it with failure; defaults to the next step in the list. A skipped step does not go there."
        },
        "switch": {
          "type": "array",
          "minItems": 1,
          "description": "Conditional transitions instead of an action: the first match wins, an entry without if is the fallback, no match goes to the next step in the list.",
          "items": {
            "type": "object",
            "required": ["next"],
            "additionalProperties": false,
            "properties": {"if": {"$ref": "#/$defs/expr"}, "next": {"type": "string", "pattern": "^[a-z][a-z0-9-]*$"}}
          }
        },
        "maxIterations": {
          "oneOf": [{"type": "integer", "minimum": 1}, {"$ref": "#/$defs/expr"}],
          "description": "How many times one visit to the stage may enter the step; defaults to engine.limits.maxIterations."
        }
      },
      "oneOf": [{"required": ["uses"]}, {"required": ["switch"]}],
      "dependentRequired": {"report": ["acceptance"]},
      "allOf": [
        {"if": {"properties": {"uses": {"const": "shell"}}, "required": ["uses"]}, "then": {"required": ["with"], "properties": {"with": {"$ref": "#/$defs/withShell"}}}},
        {"if": {"properties": {"uses": {"const": "gate"}}, "required": ["uses"]}, "then": {"properties": {"with": {"$ref": "#/$defs/withGate"}}}},
        {
          "if": {"properties": {"uses": {"const": "agent"}}, "required": ["uses"]},
          "then": {"required": ["report", "acceptance", "with"], "properties": {"with": {"$ref": "#/$defs/withAgent"}}}
        },
        {"if": {"properties": {"uses": {"const": "emit"}}, "required": ["uses"]}, "then": {"required": ["with"], "properties": {"with": {"$ref": "#/$defs/withEmit"}}}},
        {"if": {"properties": {"uses": {"const": "wait"}}, "required": ["uses"]}, "then": {"required": ["with"], "properties": {"with": {"$ref": "#/$defs/withWait"}}}}
      ]
    },
    "withShell": {
      "type": "object",
      "required": ["run"],
      "additionalProperties": false,
      "properties": {
        "run": {"type": "string", "description": "Command, run in its own process group."},
        "format": {"enum": ["exit-code", "lines", "pattern", "sarif", "junit"], "default": "exit-code"},
        "env": {
          "type": "object",
          "propertyNames": {"pattern": "^[A-Z][A-Z0-9_]*$"},
          "additionalProperties": {"type": "string"},
          "description": "Environment variables the command gets on top of the ones of the process."
        }
      }
    },
    "withGate": {
      "type": "object",
      "additionalProperties": false,
      "properties": {"id": {"type": "string", "description": "Gate id; without it, all enabled gates whose paths match the changed files."}}
    },
    "withAgent": {
      "type": "object",
      "required": ["role", "prompt"],
      "properties": {
        "role": {"type": "string", "description": "Role whose mode comes from the config roles section."},
        "prompt": {
          "type": "string",
          "pattern": "^[a-z][a-z0-9-]*(\\.[a-z][a-z0-9-]*)?/[a-z][a-z0-9-]*$",
          "description": "Step contract <owner>/<name>."
        },
        "mode": {"enum": ["session", "subagent", "headless"], "description": "Overrides the configured role mode for this step."},
        "reviewers": {
          "type": "array",
          "items": {"type": "string"},
          "description": "Reviewer prompts; a bare name is prompts/<name>.md of this stage, then of its workflow."
        },
        "procedure": {
          "type": "object",
          "required": ["from", "name"],
          "additionalProperties": false,
          "properties": {
            "from": {"type": "string", "description": "Short name of an enabled extension that declares procedures."},
            "name": {"type": "string", "description": "Key of its procedures section."}
          },
          "description": "Procedure of an extension the step wraps: the engine passes the task and takes the report, the process inside belongs to the extension."
        },
        "capability": {
          "type": "string",
          "description": "Capability of the agent extension the step uses, for example its native planning mode; without it the agent works by the contract."
        }
      },
      "additionalProperties": true,
      "$comment": "Other keys are task data for the agent; its contract names them."
    },
    "withEmit": {
      "type": "object",
      "required": ["type"],
      "additionalProperties": false,
      "properties": {
        "type": {"type": "string", "pattern": "^[a-z0-9.-]+/[a-z0-9.-]+$", "description": "A declared event type."},
        "data": {"type": "object", "description": "Data checked by the event type schema."}
      }
    },
    "withWait": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "event": {"type": "string", "pattern": "^[a-z0-9.-]+/[a-z0-9.-]+$", "description": "Event type that ends the wait."},
        "action": {
          "type": "string",
          "pattern": "^[a-z][a-z0-9-]*\\.[a-z][a-z0-9-]*$",
          "description": "Module action that every ah workflow next calls until the condition holds; its output is the output of the step. An error of the action does not fail the step and does not block the run: the step keeps waiting until the deadline and the next call asks again. The cause goes to engine/step.waiting and ah workflow next prints it."
        },
        "input": {"type": "object", "description": "Input of the action."},
        "if": {"$ref": "#/$defs/expr", "description": "Condition on the event data or the action output, read as .last.output."},
        "deadline": {
          "$ref": "#/$defs/duration",
          "description": "Wait limit; when it passes, the step fails and names the last error of the action, if there was one."
        }
      },
      "oneOf": [{"required": ["event"]}, {"required": ["action", "if"]}],
      "dependentRequired": {"input": ["action"]},
      "description": "Waits for an event of the journal or asks an action, for example about a state only a hosting knows; an unattended run ends here."
    }
  }
}
```

Что схема не видит, сверяет движок до первого шага: папка этапа есть, переход ведет на существующий id, `with` совпадает со входами этапа, значения и умолчания входов подходят к типу, выражение начинается с известного корня и читает объявленные входы, данные и шаги, тип данных известен, у обязательных данных есть источник, событие шагов `emit` и `wait` объявлено, гейт и контракт с id этапа лежат в этом этапе.

### Раздел `workflows` конфига

`$defs` в `src/engine/schemas/config.schema.json`:

```json
{
  "workflowSettings": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "inputs": {
        "type": "object",
        "description": "Input defaults; an input with layer project in workflow.yaml may be set only in the project.",
        "additionalProperties": {"type": ["string", "boolean", "integer"]},
        "x-layer": "any"
      },
      "settings": {
        "type": "object",
        "description": "Values for the settings declared in the workflow.yaml settings section.",
        "additionalProperties": true
      },
      "data": {
        "$ref": "urn:agent-harness:schema:workflow#/$defs/data",
        "x-layer": "project",
        "description": "Data that custom stages of the project share, added to the data section of workflow.yaml."
      },
      "stages": {
        "type": "object",
        "x-layer": "project",
        "description": "Parameters by place id.",
        "propertyNames": {"pattern": "^[a-z][a-z0-9-]*$"},
        "additionalProperties": {"$ref": "#/$defs/stageSettings"}
      },
      "before": {
        "type": "object",
        "x-layer": "project",
        "description": "Custom places before the named place: every transition to it enters through them.",
        "propertyNames": {"pattern": "^[a-z][a-z0-9-]*$"},
        "additionalProperties": {"type": "array", "minItems": 1, "items": {"$ref": "urn:agent-harness:schema:workflow#/$defs/place"}}
      },
      "after": {
        "type": "object",
        "x-layer": "project",
        "description": "Custom places after the named place: its success goes through them to its next, its failure and its skip go past them.",
        "propertyNames": {"pattern": "^[a-z][a-z0-9-]*$"},
        "additionalProperties": {"type": "array", "minItems": 1, "items": {"$ref": "urn:agent-harness:schema:workflow#/$defs/place"}}
      }
    }
  },
  "stageSettings": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "enabled": {"type": "boolean", "default": true, "description": "false turns the place off by default, like --skip; only for an optional place."},
      "with": {"type": "object", "description": "Stage inputs applied over with from the workflow."},
      "maxIterations": {"oneOf": [{"type": "integer", "minimum": 1}, {"type": "string"}]},
      "steps": {
        "type": "object",
        "description": "Step parameters by step id.",
        "propertyNames": {"pattern": "^[a-z][a-z0-9-]*$"},
        "additionalProperties": {"$ref": "#/$defs/stepSettings"}
      },
      "before": {
        "type": "object",
        "x-layer": "project",
        "description": "Custom steps before the named step: every transition to it enters through them.",
        "propertyNames": {"pattern": "^[a-z][a-z0-9-]*$"},
        "additionalProperties": {"type": "array", "minItems": 1, "items": {"$ref": "urn:agent-harness:schema:stage#/$defs/step"}}
      },
      "after": {
        "type": "object",
        "x-layer": "project",
        "description": "Custom steps after the named step: its success goes through them to its next, its failure and its skip go past them.",
        "propertyNames": {"pattern": "^[a-z][a-z0-9-]*$"},
        "additionalProperties": {"type": "array", "minItems": 1, "items": {"$ref": "urn:agent-harness:schema:stage#/$defs/step"}}
      }
    }
  },
  "stepSettings": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "enabled": {"type": "boolean", "default": true, "description": "Turns the step on or off."},
      "reviewers": {"type": "array", "items": {"type": "string"}, "description": "Reviewer prompts, as in the step."},
      "with": {"type": "object", "description": "Action parameters applied over with from the workflow."},
      "maxIterations": {"oneOf": [{"type": "integer", "minimum": 1}, {"type": "string"}]},
      "timeout": {"type": "string", "pattern": "^\\d+(s|m|h|d)$"},
      "retry": {"type": "integer", "minimum": 0}
    }
  }
}
```

```yaml
workflows:
  issue-dev:
    inputs: {rounds: "3"}
    stages:
      plan-accept: {enabled: false}                       # проект не согласует план
      review: {steps: {round: {reviewers: [code, requirements]}}}
      implement:
        after:
          commit: [{id: e2e, uses: shell, with: {run: npm run e2e}}]
    after:
      publish: [{id: preview}]                            # этап читает данные change
```

Свой этап `preview` лежит в `.ah/workflows/issue-dev/stages/preview/stage.yaml`, его владелец - `issue-dev.preview`, копия workflow для этого не нужна. Новые имена данных для своих этапов - раздел `workflows.issue-dev.data`. Свой план: `plan: {enabled: false}` и в `before.plan-accept` этап, который читает `feedback` и пишет `plan`. Имя встроенного этапа в этой папке без `ah workflow eject` - отказ.

### Пример `issue-dev/workflow.yaml`

```yaml
# Задача трекера или текст поручения до PR, готового к мержу; с merge: agent - до мержа.
# Файл знает этапы, их порядок и общие данные. Что делает этап - в stages/<этап>/stage.yaml.
name: issue-dev
version: 1
description: Drives a tracker issue or a text task to a merge-ready PR

inputs:   # передает тот, кто запускает: человек, агент или строка triggers; умолчание проекта - workflows.issue-dev.inputs
  issue:    {type: string, default: "", description: Tracker issue key}   # пусто - задача текстом из входа text
  text:     {type: string, default: "", description: Task text of a run without an issue key}
  base:     {type: string, default: "", layer: project, description: Base for the task branch and PR}   # пусто - настройка base
  worktree: {type: boolean, default: false, description: Separate tree/ worktree in the task directory}
  plan:     {type: string, default: agent, description: Who builds the plan (agent or a methodology name)}
  parallel: {type: string, default: "0", pattern: "^([0-9]+|max)$", layer: project, description: "Development subagents (0, N or max)"}
  skill:    {type: string, default: "", layer: project, description: Project skill from the registry}
  push:     {type: boolean, default: false, description: Push the task branch before acceptance to test it on another machine}
  replies:  {type: string, default: max, pattern: "^([1-9][0-9]*|max)$", layer: project, description: "Limit of human replies in one acceptance, the accepting reply included"}
  review:   {type: string, default: local, enum: [ci, local], needs: {ci: cicd}, layer: project, description: Where the review round runs}
  rounds:   {type: string, default: "5", pattern: "^([1-9][0-9]*|max)$", layer: project, description: Limit of review rounds (N or max)}
  tests:    {type: string, default: "", layer: project, description: Comma-separated test kinds from the tests setting}
  checks:   {type: string, default: local, enum: [local, ci, none], needs: {ci: cicd}, layer: project, description: "Where final gates run (local, CI job with ah cicd check, or none)"}
  merge:    {type: string, default: human, enum: [human, agent], layer: project, description: Who merges the PR}
  link:     {type: string, default: Closes, enum: [Closes, Refs], description: PR link to the issue}   # Refs - задача остается открытой

outputs:
  change: ${{ .data.change }}

settings:
  findings:    {type: "enum[same-pr, separate-pr, report, ignore]", default: same-pr, layer: project, description: Policy for findings outside the task}
  mergeMethod: {type: "enum[squash, merge]", default: squash, description: Task PR merge method}
  tests:       {type: map, default: {}, layer: project, description: "Test kinds by name; they run only with --tests"}

data:     # общие данные этапов в базе задачи: кто их пишет и читает, говорят writes и reads этапов
  task:          {type: string, kind: task, input: text, description: Task text}   # текст поручения, при ключе - задача трекера
  issue:         {type: string, input: issue, description: Tracker issue key}
  branch:        {type: string, description: Task branch}
  base:          {type: string, description: Base of the task branch and of the PR}
  plan:          {type: string, description: Text of the plan or a path to it}
  feedback:      {type: string, description: Findings of the human in the last acceptance}   # разобраны или человек согласен - значения нет
  message:       {type: ChangeText, description: Title of the PR and slots of its body}
  squash:        {type: map, description: Fields of the commit the accepted change folds into}
  since:         {type: string, description: Head before the human findings were fixed}
  change:        {type: int, description: PR number}
  findings:      {type: "list[Finding]", description: "Findings of the last review round, advice when it approved"}
  approved-head: {type: string, description: Head the last review round approved}
  head:          {type: string, description: Head that is ready to merge}
  link:          {type: string, input: link, description: PR link to the issue}   # Refs - задача остается открытой
  task-edit:     {type: "enum[human, kit]", description: Who edited the issue during the run}

gates:    # общие для нескольких этапов; гейт одного этапа лежит у этапа
  requirements-traced:   {run: gates/requirements_traced.py, format: sarif, description: "Every requirement the human has not dropped or deferred carries a verbatim quote from the task or from a human reply, and a repeated report keeps the numbers"}
  requirements-covered:  {run: gates/requirements_covered.py, format: sarif, description: Every task line is covered by a requirement quote or the context list}
  requirements-reported: {run: gates/requirements_reported.py, format: sarif, description: Every requirement in the step scope has a status and evidence}
  feedback-resolved:     {run: gates/feedback_resolved.py, format: sarif, description: Every finding of the human reply has a kind and a resolution}
  conflicts-traced:      {run: gates/conflicts_traced.py, format: sarif, description: Quotes in conflicts exist verbatim in base branch files and rule masks cover the affected files}

hooks:
  edit-outside-task: {event: tool.before, description: Deny edits outside the task worktree}
  edit-before-code:  {event: tool.before, description: Deny edits until the run reaches the steps that change code}   # на шаге с процедурой молчит

stages:
  - id: start            # задача и ветка
    with: {base: "${{ .inputs.base }}", worktree: "${{ .inputs.worktree }}"}

  - id: plan             # требования и план; повторный заход - замечания человека к плану
    optional: true
    maxIterations: ${{ .inputs.replies }}
    with: {planner: "${{ .inputs.plan }}"}

  - id: plan-accept      # человек согласует план или возвращает его с замечаниями
    stage: accept
    optional: true
    if: ${{ .run.attended && .data.plan != null }}
    maxIterations: ${{ .inputs.replies }}
    with: {subject: "${{ .data.plan }}"}
    onFailure: plan

  - id: implement        # код, упрощение и коммиты; повторный заход - замечания человека к изменению
    maxIterations: ${{ .inputs.replies }}
    with:
      planner: "${{ .inputs.plan }}"
      parallel: "${{ .inputs.parallel }}"
      skill: "${{ .inputs.skill }}"
      push: "${{ .inputs.push }}"

  - id: change-accept    # человек согласует изменение до PR
    stage: accept
    optional: true
    if: ${{ .run.attended }}
    maxIterations: ${{ .inputs.replies }}
    with: {subject: "Change of the branch ${{ .data.branch }}"}
    onFailure: implement

  - id: publish          # один коммит разработки после приемки, черновой PR, связь с задачей
    with: {accepted: "${{ .stages.change-accept.outcome == \"success\" }}", push: "${{ .inputs.push }}"}

  - id: review           # вердикт "изменить" - failure, срыв круга - blocked
    optional: true
    maxIterations: ${{ .inputs.rounds }}
    with: {review: "${{ .inputs.review }}"}
    onFailure: fix
    next: verify

  - id: fix              # идет только по вердикту ревью
    maxIterations: ${{ .inputs.rounds }}
    with: {parallel: "${{ .inputs.parallel }}"}
    next: review

  - id: verify           # итог требований и виды тестирования
    with: {tests: "${{ .inputs.tests }}"}
    onFailure:           # задачу исправили во время запуска - снова с начала; другое падение кончает запуск
      - {if: "${{ .data.task-edit == \"human\" }}", next: start, resetIterations: true}
      - {if: "${{ .data.task-edit == \"kit\" }}", next: start}

  - id: ready            # все гейты checks по полному диффу, PR из черновика
    with: {checks: "${{ .inputs.checks }}"}

  - id: finish           # мерж, закрытие задачи, уборка
    with: {merge: "${{ .inputs.merge }}"}
```

### Пример этапа

`stages/accept/stage.yaml`:

```yaml
# Останавливает агента и ждет человека. Что принимают и кто исправит замечания, этап не знает.
description: Hands control to a human until the subject is accepted or returned with findings
inputs:
  subject: {type: string, description: What the human accepts}
writes:
  feedback: ${{ .steps.reply.output.text }}   # после согласия - null: замечания не придут снова
gates:
  criteria-listed: {run: gates/criteria_listed.py, format: sarif, description: Every open requirement has a check for the human}
steps:
  - id: brief            # что принимают и что проверить по каждому открытому требованию
    uses: agent
    with: {role: developer, prompt: issue-dev.accept/brief, subject: "${{ .inputs.subject }}"}
    report: issue-dev.accept/brief
    acceptance: [issue-dev.accept/criteria-listed]
  - id: reply            # сообщение в сессии или ah workflow accept; срока нет
    uses: wait
    with: {event: engine/human.reply}
  - id: verdict
    switch:
      - {if: "${{ .steps.reply.output.accepted }}", next: end}
      - {next: fail}
```

`stages/plan/stage.yaml`:

```yaml
# План строит агент или методология. Процесс методологии этапу не виден: внутрь идут задача и замечания, наружу - отчет.
description: Splits the task into requirements and builds a plan
inputs:
  planner: {type: string, default: agent, description: agent or a methodology name}
reads:
  task:     required
  feedback: optional     # замечания человека к прошлому плану
writes:
  plan:     '${{ .inputs.planner == "agent" ? .steps.plan.output.plan : .steps.procedure.output.plan }}'
  feedback: null         # разобраны
steps:
  - id: plan             # свое планирование агента с проверяющими постановки
    if: ${{ .inputs.planner == "agent" }}
    uses: agent
    with:
      role: developer
      prompt: issue-dev.plan/plan
      capability: plan
      reviewers: [requirements, architecture, performance, complexity]
      task: "${{ .data.task }}"
      feedback: "${{ .data.feedback }}"
    report: issue-dev.plan/plan
    acceptance:
      - issue-dev/requirements-traced
      - issue-dev/requirements-covered
      - {gate: issue-dev/feedback-resolved, if: "${{ .data.feedback != null }}"}
  - id: procedure        # процесс методологии целиком: свои циклы, вопросы и проверки
    if: ${{ .inputs.planner != "agent" }}
    uses: agent
    with:
      role: developer
      prompt: issue-dev.plan/procedure
      procedure: {from: "${{ .inputs.planner }}", name: plan}
      task: "${{ .data.task }}"
      feedback: "${{ .data.feedback }}"
    report: issue-dev.plan/procedure
    acceptance:
      - issue-dev/requirements-traced
      - issue-dev/requirements-covered
      - {gate: issue-dev/feedback-resolved, if: "${{ .data.feedback != null }}"}
```

### Методология

Процесс методологии идет внутри шага целиком: свои циклы, вопросы человеку и проверки. Конвейер дает ему вход и берет отчет.

- **Вход** - текст задачи, правила проекта, замечания человека к прошлому результату. **Выход** - отчет шага `procedure`: требования с цитатами, затронутые пути, совет по тестам, план или путь к нему.
- **Свой шаг.** `plan` и `implement` держат две ветви: шаг агента и шаг `procedure`. Проверяющие постановки, возможность `plan` агента и параметр `parallel` есть только у шага агента.
- **Выбор.** `procedure.from` - короткое имя расширения. Функция выражений `procedure(from, name)` истинна, если подключенное расширение дает эту процедуру и пройдена та, что названа в ее `requires`. Поэтому `implement` методологии идет, только если она же строила план, иначе работает шаг агента.
- **Отказ до старта.** Движок спрашивает `detect` для каждого шага с процедурой, который пойдет по входам запуска. Расширения нет или оно отказало - `ah workflow run` отказывает.
- **Вопросы методологии.** Агент задает их в сессии и заканчивает ход. Правило `stop-continue` на шаге с процедурой молчит, счетчик `stopContinues` не растет, заход на этап тот же. Ответ человека идет к модели: `engine/human.reply` пишется, только пока запуск ждет его на шаге `wait`.
- **Правила хуков.** `edit-before-code` на шаге с процедурой молчит: какие файлы пишет методология, решает она. Правка вне рабочей копии задачи запрещена и ей.
- **Замечания приемки** получает та же процедура полем `feedback`, план она отдает в те же данные `plan`, что и агент. Какие свои шаги повторить, решает она.
- **Гейты приемки** сверяют отчет шага с задачей и диффом, файлы методологии они не разбирают. Полей методологии в контрактах этапов нет: гейт `methodology/requirements-registry` сам сверяет реестр с диффом.

### Запуск другого workflow по событию

```yaml
cicd:
  triggers:
    review:       {on: label, label: run-review, workflow: issue-dev, stage: review}
    release-fix:  {on: event, event: release.checks/fix.requested, workflow: issue-dev}
    diagnose-fix: {on: event, event: diagnose.record/fix.requested, workflow: issue-dev}
```

- Подписчик - модуль `cicd` общим действием `event`, как `notify`. Он находит строки с этим типом события и начинает задание CI действием `dispatch` своего расширения. Движок о подписчике не знает.
- Поля данных события, одноименные входам workflow, становятся входами, `with` строки сильнее. Поэтому `release.checks/fix.requested` несет `issue` и `base`, а `diagnose.record/fix.requested` - `issue` и `link: Refs`.
- Входы строки `on: label` и `on: mention` дает хостинг: `change` - номер PR, `issue` - ключ задачи, у `mention` еще `comment`. До запуска доходят только объявленные входы, а у строки с `stage` - входы этапа и данные, которые он читает. Без ключа этап `review` берет задачу по связи PR.
- Строки нет - задача заведена, правку начинает человек.
- `release` в сессии ждет новой головы своей ветки 3 дня и снова проверяет ее, предел - `engine.limits.maxIterations`. В задании CI он кончается событием `release/release.failed`, после мержа правки его запускают снова: ветку и PR он находит.

### Версия workflow

- `version` - целое. Растет, когда конфиг, строка `triggers` или копия, написанные под прошлую версию, могут перестать работать: вход, выход, место, шаг, данные, гейт или событие удалены, переименованы или сменили смысл, вход стал обязательным. Новое с умолчанием версию не меняет.
- `engine/run.started` пишет `workflow`, `version`, `stage` и `skip`. Запуск идет по снимку `workflow.yaml` и `stage.yaml`.
- Копия после `ah workflow eject` хранит версию, с которой снята. `ah doctor` называет расхождение, а при разных версиях - обе. Перенос правок - за проектом.

### События этапов

| Событие | Данные |
| --- | --- |
| `engine/stage.started` | `iteration` |
| `engine/stage.finished` | `data` - что этап записал |
| `engine/stage.failed` | `step`, `reason`, `data` |
| `engine/stage.skipped` | `by`: `condition`, `flag`, `config` или `command`; `reason` |

Имена workflow и места - поля `workflow` и `stage` самого события. `notify` берет их оттуда и о составе workflow не знает.

### Граница имен

Тест границ `tests/core/test_boundaries.py`: в файлах `src/workflows/<w>/` нет имени другого workflow, в `stages/<s>/` нет имени другого этапа и корня `.stages`, в `src/core/` и `src/engine/` нет имен данных. Имя - это id владельца перед `/` или значение `workflow` в `with`: слова `plan` и `review` сами по себе не нарушение.

## Project Structure

```text
src/
├── ah.py              # лаунчер
└── core/
    ├── __init__.py  refusal.py  names.py  messages.py  messages.env
    ├── api/cli.py     # общие функции CLI модуля
    ├── cli/           # поиск команды, справка, отказы; файл на команду комплекта
    │   └── console/   # разбор usage и вывод
    ├── config/        # проект, пути машины, слои, действующий конфиг, запись
    ├── registry/      # объявления выпуска и частей, расширения, вызов действий, сверка типов
    ├── context/       # git, маски, тексты проекта
    ├── gates/         # форматы вывода гейтов и их запуск
    ├── install/       # выпуск, init, sync, upgrade, eject, doctor
    ├── doctor/        # проверки ядра, файл на проверку
    ├── storage/       # контракт хранилища и выбор адаптера; database/ - адаптер
    ├── journal/       # службы: записи ah sync, маскирование
    └── lib/           # json_schema.py, yaml.py
src/engine/
├── commands.json  events.json  hooks.json  messages.env
├── owners.py          # workflow как владельцы для ядра
├── launch.py          # проверки до первого шага
├── cli/               # команды ah workflow, файл на команду
├── api/               # engine.api: types.py, journal, context, workflows, hooks
├── context/           # реестр правил проекта
├── journal/           # службы журнала: каталог состояния, чтение, архив, удаление
├── doctor/            # config, input-needs, journal-size, registry, workflow-version
├── prompts/           # общая часть контракта шага
└── schemas/
src/modules/{agents,cicd,git,tools}/cli/   # команды модулей, файл на команду
src/workflows/<workflow>/   # раздел "Workflow, этапы и шаги"
docs/core/README.md    # адреса выпуска и точки входа кода модулей
```

**Structure Decision**: раскладка из [modules.md](../../docs/maintainers/architecture/modules.md#структура-репозитория-комплекта), тела функций `src/core/api/` вызывают эти пакеты.
