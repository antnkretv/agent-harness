# Implementation Plan: ядро 2.0 без движка

**Branch**: `feat/279-core-without-engine` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

## Summary

Код `src/ah.py` и `src/core/` по объявлениям контракта: лаунчер, конфиг, загрузчик, doctor, установка, тексты проекта и гейты вне запуска. Команды CLI разделены по владельцам, CLI модуля лежит в его каталоге. Ядро не знает, что стоит над ним: движок - часть `src/engine/`, которую ядро грузит по объявлениям (#283). Код исполнителя, журнала и хуков - #280.

## Technical Context

**Language/Version**: Python, версия - [`src/kit.json`](../../src/kit.json)

**Primary Dependencies**: стандартная библиотека и PyYAML, версия закреплена в `pyproject.toml`

**Storage**: файлы `.ah/`, кеш и конфиг машины, `state.db` машины для записей `ah sync`

**Testing**: `tests/core/` на своих тестовых модулях без `src/engine/`, `tests/engine/`, тест границ; `mypy --strict` по `src/`

**Target Platform**: `platforms` в `src/kit.json`

**Constraints**: [ADR 0001](../../docs/maintainers/adr/0001-parts-and-boundaries.md), [0011](../../docs/maintainers/adr/0011-workflow-customization.md), [0012](../../docs/maintainers/adr/0012-configuration-layers.md), [0016](../../docs/maintainers/adr/0016-cross-module-call.md); `ah agents hook` вне запуска быстрее 150 мс

**Scale/Scope**: участки `core` и `engine`, объявления модулей и workflow, которые называет граница; `cli.py` модулей `agents`, `cicd`, `git` и `tools`

## Constitution Check

- [x] **MVP и подтвержденная польза:** только то, что проверяют тесты ядра и называют объявления.
- [x] **Общие требования harness:** контракт меняется решением владельца только для разделения CLI и границы ядра, новых ADR нет, правятся действующие, 0014 удален.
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
| Имена команд | Префикс `workflow` стоит в самих именах `commands.json`, имя модуля ядро добавляет к `usage` из `module.json` | Объявление модуля не повторяет его имя, а чужой префикс в нем не напишешь |
| Код команды модуля | Функция `cli.py` с именем команды, пробел и дефис - подчеркивание. Поле `action` убрано | То же правило, что у действий и проверок doctor, реестра функций нет |
| Аргументы команды модуля | Функция получает `Command` с аргументами как есть, разбор по `usage` - `cli.parse` по ее вызову | Решение владельца: новая форма аргумента не требует правки ядра |
| Общие функции CLI | `core/api/cli.py`: `parse`, `invoke`, `finish`, `write`, `sync`, `Refusal` и коды | Модуль импортирует только `core.api`. `invoke` сам отказывает на `error` и `pending` |
| Подключен ли модуль | Ядро сверяет до загрузки `cli.py` | Отказ одинаков у всех модулей и не зависит от их кода |
| Секрет в выводе модуля | Скрыт в ответе `invoke` и в `write` | Ответ действия печатают и обычным `print`, а текст модуль собирает и из аргументов |
| Имя модуля занято командой ядра | Отказ загрузчика, как при испорченном объявлении | Иначе команды модуля молча пропали бы |
| Код команд | `core/cli/commands.py` - комплект, `core/cli/modules.py` - вызов `cli.py` части и модуля, `engine/cli.py` - команды движка | Часть и модуль вызываются одним путем |
| Тексты для людей | Реестр `src/core/messages.env`, код берет текст функцией `msg` по ключу | Решение владельца. Прежнее требование архитектуры "каталога нет" исправлено |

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
| `on` и `ci` | Одно поле меток. Метки объявляют владельцы, ядро сравнивает строки | Слова `ci` и id шагов уходят из ядра |
| `git.base` | Настройка ядра `base` | База нужна диффу гейтов, а не только модулю `git` |
| Вопросы `ah init` о модулях | Поле `ask` в `module.json` | Ядро не перечисляет модули |
| Серверы, журналы, доставка событий | Общие действия `servers`, `logs`, `event`. Тип ответа лежит у того, кто зовет: `logs` и `event` - в `src/engine/api/types.py`, `servers` - в `src/modules/tools/types.py`, остальные модули отдают `map` | Имя модуля не нужно ни движку, ни `tools`, а форма сервера не нужна никому, кроме `tools` |
| `tests.kinds` | Настройка `tests` workflow `develop`, проверка - раздел `doctor` в `workflow.yaml` | Флаг `--tests` и роль `tester` есть только у него |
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
    yield Owner("develop", "workflow", directory, lambda: {
        "gates": {}, "doctor": {}, "labels": ["implement", "verify"], "always": ["develop/requirements-traced"],
        "config": {"workflows.develop.inputs.rounds": {"type": "string", "default": "5", "layer": "project"}}})
```

- `config` - слитый конфиг: шаги, которые вставил проект, тоже дают метки и приемку.
- Объявление владельца - функция: разбор всех workflow занимает 0,2 с, а нужен он не каждой команде. Негодный файл отказывает при первом чтении объявления.
- Путь настройки в `config` начинается с `<раздел>.<владелец>`: по нему ядро читает только нужных владельцев.

Остальные файлы части:

- `commands.json` - раздел команд с заголовком справки `title`. Команду исполняет функция `cli.py` с ее именем: `ah workflow run` - `workflow_run(invocation)`.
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
  develop:
    inputs: {rounds: "5"}
    settings:
      tests: {e2e: {run: npm run e2e, format: junit}}
notify:
  engine/run.blocked: [change-comment]
```

Вход и проверка в `src/workflows/develop/workflow.yaml`:

```yaml
inputs:
  rounds: {type: string, default: "5", layer: project}
doctor:
  tests: {description: Test kinds match the schema and their commands are available}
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
engine.api.workflows.start("develop", inputs, source="ci:123", attended=False)
```

### Молчание `ah agents hook`

1. Лаунчер исполняет команду как обычно. Пометку он не читает, пока нет отказа.
2. При любом отказе - нет выпуска, библиотеки, проекта, ошибка кода - лаунчер берет первое слово команды, сверяет его с формой имени модуля и читает `modules/<слово>/module.json` из своего пакета. Нашел `silent` у этой команды - код 0 без вывода.
3. Ядро грузит объявление одного модуля и его `cli.py`. Подключен ли модуль, сверяет первый вызов действия.
4. `hook` спрашивает `engine.api`, есть ли запуск в этом каталоге. Нет запуска и событие не `prompt.submit` - выход. Конфиг при этом не прочитан.

### Доработка по ревью

- `develop` ждет вердикта в своем запуске. При `review: ci` вердикт пишет другое задание, поэтому шаг ожидания спрашивает действие `git` при каждом `ah workflow next`, а не ждет события в своей базе. Границу круга - последний отзыв до установки метки `run-review` - сессия и задание CI берут с git-хостинга одним и тем же шагом.
- Так же шаг ожидания мержа узнает о мерже.
- Задачу, которую начал CI, разработчик продолжает командой `ah workflow run develop --issue <ключ>`: `start` и `publish` находят ветку и PR, требования шаг `plan` строит заново.
- Поздняя приемка `--from accept` уходит вместе с входом `from`: на открытом PR человек пишет замечания отзывом.

## Project Structure

```text
src/
├── ah.py              # лаунчер
└── core/
    ├── __init__.py  refusal.py  names.py  messages.py  messages.env
    ├── api/cli.py     # общие функции CLI модуля
    ├── cli/           # разбор usage, справка, команды комплекта, вызов CLI частей и модулей, вывод
    ├── config/        # проект, пути машины, слои, действующий конфиг, запись
    ├── registry/      # объявления выпуска и частей, расширения, вызов действий, сверка типов
    ├── context/       # git, маски, тексты проекта
    ├── gates/         # форматы вывода гейтов и их запуск
    ├── install/       # выпуск, init, sync, upgrade, eject, doctor
    ├── journal/       # база машины, маскирование
    └── lib/           # json_schema.py, yaml.py
src/engine/
├── commands.json  events.json  hooks.json  doctor.json  messages.env
├── owners.py          # workflow как владельцы для ядра
├── cli.py             # команды ah workflow
├── api/               # engine.api: types.py, journal, context, workflows, hooks
├── context/           # реестр правил проекта
├── doctor/            # config, input-needs, registry
├── prompts/           # общая часть контракта шага
└── schemas/
src/modules/{agents,cicd,git,tools}/cli.py   # команды модулей
src/workflows/develop/{types.py,doctor/}     # виды тестирования
docs/core/README.md    # адреса выпуска и точки входа кода модулей
```

**Structure Decision**: раскладка из [modules.md](../../docs/maintainers/architecture/modules.md#структура-репозитория-комплекта), тела функций `src/core/api/` вызывают эти пакеты.
