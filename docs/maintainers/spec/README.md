# agent-harness 2.0.0: контракты, конфиги, workflow, типы

Пакет описывает выпуск 2.0.0 файлами выпуска. Контракты комплекта лежат в [`src/`](../../../src/) репозитория по путям выпуска, здесь - соглашения и примеры файлов проекта и машины. Типы заданы схемами JSON и модулями Python `types.py`. До этапа 3 плана реализации функции `engine.api` о запуске - `context.current`, чтение и запись журнала, `workflows.start` - бросают `NotImplementedError`.

Источник - снимок архитектуры [architecture/](../architecture/README.md) и [ADR](../adr/README.md). Снимок писался раньше контрактов: форму файлов, поля и перечни задают контракты в `src/`, снимок на них ссылается.

Форматы и общие имена описаны в [CONVENTIONS.md](CONVENTIONS.md).

## Состав

| Путь | Что это |
| --- | --- |
| `src/kit.json` | Версия выпуска, версия Python, версия схемы, части комплекта |
| `src/core/schemas/` | JSON Schema: `config`, `kit`, `core`, `module`, `extension`, `lock` |
| `src/core/api/` | Типы `core.api`, которые модули импортируют: находка, гейт, конфиг, дифф, процесс, конверт действия, межмодульный вызов `call`, функции команд CLI |
| `src/core/commands.json` | Команды CLI комплекта, коды выхода, форма вывода |
| `src/core/doctor/` | Проверки doctor ядра, файл на проверку |
| `src/engine/` | Объявления движка: команды `ah workflow`, события журнала, правила хуков |
| `src/engine/doctor/` | Проверки doctor движка |
| `src/engine/schemas/` | JSON Schema движка: `workflow`, `stage`, `step-report`, `event`, `registry` и дополнения схем ядра |
| `src/engine/api/` | Типы `engine.api`: запуск, журнал, событие, хук, контекст и отчет шага, `workflows.start` |
| `src/modules/<модуль>/module.json` | Контракт модуля: настройки с умолчаниями, действия, команды, события, гейты, хуки |
| `src/modules/<модуль>/types.py` | Вход и выход действий, `Protocol` расширения |
| `src/modules/<модуль>/commands/<команда>.py` | Код команды CLI модуля |
| `src/modules/<модуль>/doctor/`, `<модуль>_<расширение>/doctor/` | Проверки doctor модуля и расширения. До этапа 5 часть из них - заготовки, которые бросают `NotImplementedError` |
| `src/modules/<модуль>/extensions/<имя>/extension.json` | Контракт расширения: detect (у трекера нет), настройки, реализованные действия, гейты, инструменты, возможности |
| `src/modules/cicd/extensions/*/files/` | Шаблоны файлов CI, которые расширение пишет в проект |
| `src/modules/cicd/extensions/*/snippets/` | Готовые куски для файла CI, который ведет сам проект |
| `src/modules/git/templates/` | Тексты коммита, тела PR, закрытия PR |
| `src/workflows/<имя>/workflow.yaml` | Версия, входы, выходы, настройки, общие данные этапов, общие гейты и порядок этапов |
| `src/workflows/<имя>/stages/<этап>/stage.yaml` | Входы, данные, которые этап читает и пишет, шаги, гейты приемки и события этапа |
| `src/workflows/<имя>/stages/<этап>/contracts/<шаг>.md` | Контракт шага агента: шапка YAML с id и полями отчета, тело - задание агенту |
| `templates/` этапа и workflow | Тексты со слотами `${имя}` - поля отчета шага: ответ, диагноз, заметка выпуска. Исключения - `summary.md` у `issue-dev`: слоты заполняет движок, и `deferral.md` этапа `ready`: слова отсрочки для гейта `findings-in-pr`, без слотов |
| `project/` | Что попадает в git проекта, по режимам; [project/README.md](project/README.md) |
| `machine/` | Файл машины `~/.config/agent-harness/config.yaml`, локальный конфиг, итог `ah show config` |

Модули 2.0.0: git, tracker, agents, stack, cicd, environments, notify, tools, docs, security, observability, methodology.

Расширения 2.0.0:
- git: github, gitlab;
- tracker: github-issues, gitlab-issues, jira;
- agents: cursor, claude-code, codex;
- stack: node, dotnet;
- cicd: github-actions, gitlab-ci;
- environments: linux, web;
- notify: change-comment, slack;
- tools: lsp;
- docs: vale;
- security: gitleaks;
- observability: alertmanager, prometheus, loki, tempo;
- methodology: speckit, superpowers.

Workflow: issue-dev, release, diagnose, reply.

## Как читать

- "Типы" - JSON Schema для файлов и `types.py` для входа и выхода действий. Расширение с кодом получает вход JSON на stdin и отдает `ActionResult` на stdout.
- Пометка `вывод` значит, что снимок молчит, а значение выведено из соседних решений. Остальное взято из снимка и ADR. В JSON пометок нет: объявления и схемы комментариев не несут ([ADR 0003](../adr/0003-workflow-format-and-runner.md)).
- Файлы в `project/` - реальный итог `ah init` для ответа, который описан в шапке `project/*/.ah/config.yaml`. Файлы CI - это шаблоны `cicd`, отрисованные для этого ответа. `<sha40>` и нули в `lock.json` - заглушки до выпуска.
- Шаблоны файлов CI с `{{...}}` не являются валидным YAML, так задумано.

## Проверено

- Все YAML и JSON разбираются, mypy по всем `.py` чистый.
- `kit.json`, `module.json`, `extension.json`, `workflow.yaml`, `stage.yaml`, конфиги и `lock.json` проходят схемы ядра и движка.
- Каждый `uses: <модуль>.<действие>` есть в `module.json`. Каждое действие `by: extension` перечислено у расширений, кроме необязательных:
  - `init` у superpowers;
  - у источников observability `alerts` или `query` по виду сигнала.
- Каждый шаг `agent` ссылается полем `report` на существующий `contracts/<шаг>.md`, у шага есть `acceptance`. Шапка контракта разбирается и содержит только `id` и `report`.
- Каждая ссылка на гейт и событие ведет к объявлению, на проверку doctor - к файлу.
- Файлы CI в `project/` совпадают с шаблонами `cicd` с точностью до подстановок.
