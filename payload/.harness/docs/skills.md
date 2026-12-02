# Скиллы комплекта

Скилл - инструкция под задачу определенного рода. Правило одно: при релевантной задаче агент **читает и следует** указанному `SKILL.md` (явная ссылка пользователя тоже ок).

Все скиллы проекта живут в одном экземпляре в `.agents/skills/`, независимо от области и используемого ИИ-агента. Точка входа агента - [AGENTS.md](../AGENTS.md); правила письма для документации - [documentation](../../.agents/rules/documentation.md).

Каталог не привязан к конкретному агенту. Проектные правила перечислены в разделе `rules.own` манифеста [`.harness/project/manifest.json`](../project/manifest.json) ([как снять правило](../README.md#как-снять-правило)); скилл из раздела "Проектные скиллы" [индекса проекта](../../.agents/skills/README.md) без записи в реестре отклоняет `check-agent-files.py`.

Скиллы методологии приходят с комплектом harness и обновляются вместе с ним: факты проекта они не повторяют, а читают из манифеста [`.harness/project/manifest.json`](../project/manifest.json) и карты областей [`.harness/project/area-map.json`](../project/area-map.json). Свое правило пишется в скилл проекта или в `docs/`, а не дописывается в тело скилла методологии. Контракт слоя - [`.harness/README.md`](../README.md).

## Вендорные скиллы

Тело обновляется поставкой и локальных добавлений не сохраняет.

### Spec Kit

Поставка - `specify init --here --integration claude --script sh` на теге первоисточника из `tools/vendor.json` репозитория комплекта, тела скиллов и скрипты - как в рендере. Конвейер и два трека - [`.harness/docs/sdd.md`](sdd.md). Надстройка `speckit-market` (рыночная сверка перед `clarify`) вендорной не является и перечислена ниже среди скиллов методологии. Свое комплект держит отдельно от поставки: шаблоны `plan`, `spec` и `tasks` - переопределения в `.specify/templates/overrides/`, которые Spec Kit ставит выше поставочных, а конфигурация установки - нумерация треков по времени в `.specify/init-options.json`, шаг `clarify` в `.specify/workflows/speckit/workflow.yml` и `feature.json` в git (строка `.specify/.gitignore`).

| Скилл | Когда опираться |
| --- | --- |
| [speckit-specify](../../.agents/skills/speckit-specify/SKILL.md) | Спека фичи из описания |
| [speckit-plan](../../.agents/skills/speckit-plan/SKILL.md) | План реализации / design-артефакты |
| [speckit-tasks](../../.agents/skills/speckit-tasks/SKILL.md) | `tasks.md` по плану |
| [speckit-clarify](../../.agents/skills/speckit-clarify/SKILL.md) | До пяти уточняющих вопросов по спеке перед планом |
| [speckit-analyze](../../.agents/skills/speckit-analyze/SKILL.md) | Кросс-проверка spec / plan / tasks |
| [speckit-implement](../../.agents/skills/speckit-implement/SKILL.md) | Выполнение задач из `tasks.md` |
| [speckit-converge](../../.agents/skills/speckit-converge/SKILL.md) | Добор недоделанного после `implement`: остаток дописывается в `tasks.md` |
| [speckit-checklist](../../.agents/skills/speckit-checklist/SKILL.md) | Чеклист по требованиям фичи |
| [speckit-constitution](../../.agents/skills/speckit-constitution/SKILL.md) | Конституция проекта; шаблоны и команды читают ее сами |

`speckit-taskstoissues` исключен из поставки.
При обновлении не восстанавливать скилл и его запись в манифесте интеграции.

Скилл чужой поставки проект подключает сам: каталог копией поставки в `.agents/skills/<имя>/`, строка в раздел "Подключенные поставки" [индекса проекта](../../.agents/skills/README.md) (раздела нет - проект заводит его с первой такой поставкой) и имя в `docs.vendoredSkills` манифеста - тогда гейты не требуют от них правил проекта.

## Скиллы методологии

### Методология

| Скилл | Когда опираться |
| --- | --- |
| [architecture-review](../../.agents/skills/architecture-review/SKILL.md) | Независимое сценарное ревью PR, ADR, RFC, спецификации или существующей архитектуры |
| [review](../../.agents/skills/review/SKILL.md) | Ревью PR на шаге review issue-dev: удаленный круг и локальный fallback |
| [code-simplifier](../../.agents/skills/code-simplifier/SKILL.md) | Упрощение диффа перед кругом ревью (issue-dev, стадия simplify) |
| [issue-dev](../../.agents/skills/issue-dev/SKILL.md) | Конвейер через issues репозитория: захват задачи, рабочая ветка, черновой PR со связью с задачей, ревью меткой, Draft и Ready |
{{#if module:release/tag-flow}}| [release](../../.agents/skills/release/SKILL.md) | Выпуск релиза по просьбе человека: срез, Ready, ожидание выката, итог и правка сбоя |
{{/if}}| [speckit-market](../../.agents/skills/speckit-market/SKILL.md) | Рыночная сверка спеки перед `clarify`: что рынок умеет по этой функции, чем заказ расходится с практикой, какие вопросы задать |
| [log-inventory](../../.agents/skills/log-inventory/SKILL.md) | Инвентаризация реестров сообщений: журналы, ошибки, словари интерфейса и `messages.env` - выгрузка, разбор по группам необходимости и уровню, удаление шума |
| [docs-text](../../.agents/skills/docs-text/SKILL.md) | Правила письма docs / комментарии / сообщения; механический слой реестров текста - Vale (`HumanizedText`, [`.vale.ini`](../../.vale.ini)), гейт - [`vale-lint.py`](../scripts/check/vale-lint.py); документы, коммиты и публикации Vale не читает. Скиллы, `.specify/` и `specs/` под правила не попадают - это машинный текст |
| [code-docs](../../.agents/skills/code-docs/SKILL.md) | XML-doc, JSDoc и TSDoc: контракт, границы и условия результата по коду; механический слой - гейт [`check-comments.py`](../scripts/check/check-comments.py) |
