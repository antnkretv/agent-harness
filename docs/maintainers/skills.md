# Скиллы комплекта

Скилл - инструкция под задачу определенного рода. При релевантной задаче агент **читает и выполняет** указанный `SKILL.md`; явная ссылка пользователя тоже подходит.

Все скиллы проекта лежат в одном экземпляре в `.agents/skills/`, какими бы ни были область и ИИ-агент. Точка входа агента - [AGENTS.md](../../payload/.harness/AGENTS.md); правила письма для документации - [documentation](../../payload/.agents/rules/ah-documentation.md).

Каталог не привязан к конкретному агенту. Проектные правила перечислены своими записями раздела `rules` манифеста `.harness/project/manifest.json` ([как снять правило](../reference/harness-parameters.md#как-снять-правило)). Скилл проекта агент находит по `name` и `description` своего `SKILL.md`: отдельного индекса скиллов нет.

Скиллы методологии приходят с комплектом harness и обновляются вместе с ним. Факты проекта они не повторяют, а читают из манифеста `.harness/project/manifest.json`; области строит [`areas.py`](../../payload/.harness/scripts/areas.py). Свое правило пиши в скилл проекта или в `docs/`, а не в тело скилла методологии. Скиллы методологии, кроме `ah-release` и скиллов Spec Kit, ставятся всегда: их модули - `release/tag-flow` и `sdd/speckit`. Устройство конвейера - [`ah-issue-dev/pipeline.md`](../../payload/.agents/skills/ah-issue-dev/pipeline.md).

## Вендорные скиллы

Тело обновляется поставкой и локальных добавлений не сохраняет.

### Spec Kit

Поставка - `specify init --here --integration claude --script sh` на закрепленном коммите первоисточника из `tools/vendor.json` репозитория комплекта ([вендорные скиллы](../../MAINTAINING.md#вендорные-скиллы)). Тела скиллов и скрипты остаются как в рендере. Конвейер и два трека - [`.agents/rules/ah-specs.md`](../../payload/.agents/rules/ah-specs.md).

Надстройка `speckit-market` (рыночная сверка перед `clarify`) не вендорная: она перечислена ниже среди скиллов методологии.

Свое комплект держит отдельно от поставки:

- шаблоны `plan`, `spec` и `tasks` - переопределения в `.specify/templates/overrides/`, Spec Kit ставит их выше поставочных;
- **Конфигурация установки:** нумерация треков по времени в `.specify/init-options.json`, `verdict_input` шагов ревью в `.specify/workflows/speckit/workflow.yml` (шаги и их порядок, в том числе `clarify`, задает поставка), хук `before_clarify` в `.specify/extensions.yml` и `feature.json` в git (строка `.specify/.gitignore`).

| Скилл | Когда опираться |
| --- | --- |
| [speckit-specify](../../payload/.agents/skills/speckit-specify/SKILL.md) | Спека фичи из описания |
| [speckit-plan](../../payload/.agents/skills/speckit-plan/SKILL.md) | План реализации / design-артефакты |
| [speckit-tasks](../../payload/.agents/skills/speckit-tasks/SKILL.md) | `tasks.md` по плану |
| [speckit-clarify](../../payload/.agents/skills/speckit-clarify/SKILL.md) | До пяти уточняющих вопросов по спеке перед планом |
| [speckit-analyze](../../payload/.agents/skills/speckit-analyze/SKILL.md) | Кросс-проверка spec / plan / tasks |
| [speckit-implement](../../payload/.agents/skills/speckit-implement/SKILL.md) | Выполнение задач из `tasks.md` |
| [speckit-converge](../../payload/.agents/skills/speckit-converge/SKILL.md) | Добор недоделанного после `implement`: остаток дописывается в `tasks.md` |
| [speckit-checklist](../../payload/.agents/skills/speckit-checklist/SKILL.md) | Чеклист по требованиям фичи |
| [speckit-constitution](../../payload/.agents/skills/speckit-constitution/SKILL.md) | Конституция проекта; шаблоны и команды читают ее сами |

`speckit-taskstoissues` исключен из поставки.
При обновлении не восстанавливай ни скилл, ни его запись в манифесте интеграции.

Скилл чужой поставки проект подключает сам: копирует каталог поставки в `.agents/skills/<имя>/`.

- Собственные скиллы комплекта называются с префиксом `ah-` (`ah-issue-dev`, `ah-review`), чтобы в
  `.agents/skills/` проекта их было видно рядом со скиллами команды.
- Скиллы под конкретный стек и инструменты (Aspire, Grafana, документация .NET, draw.io) комплект не
  ставит: команда подключает их сама в `.agents/skills/<имя>/`.

Вендорная поставка - Spec Kit ([раздел Spec Kit](#spec-kit)). `tools/kit.py vendor`
ставит ее `specify init` на коммите первоисточника из [`tools/vendor.json`](../../tools/vendor.json) и пишет
поставку в `payload/`, запись ее файлам дают правила `kit.json`; `--update` сначала закрепляет коммит HEAD
первоисточника. Скиллы Spec Kit и расширение `speckit-market` носят имена поставки.

## Скиллы методологии

### Методология

| Скилл | Когда опираться |
| --- | --- |
| [ah-architecture-review](../../payload/.agents/skills/ah-architecture-review/SKILL.md) | Независимое сценарное ревью PR, ADR, RFC, спецификации или существующей архитектуры |
| [ah-review](../../payload/.agents/skills/ah-review/SKILL.md) | Ревью PR на шаге review ah-issue-dev: удаленный круг и локальный fallback |
| [ah-code-simplifier](../../payload/.agents/skills/ah-code-simplifier/SKILL.md) | Упрощение диффа перед кругом ревью (ah-issue-dev, стадия simplify) |
| [ah-issue-dev](../../payload/.agents/skills/ah-issue-dev/SKILL.md) | Конвейер через issues репозитория: захват задачи, рабочая ветка, черновой PR со связью с задачей, ревью меткой, Draft и Ready |
| [ah-release](../../payload/.agents/skills/ah-release/SKILL.md) | Выпуск релиза по просьбе человека: срез, Ready, ожидание выката, итог и правка сбоя; ставится с модулем `release/tag-flow` |
| [speckit-market](../../payload/.agents/skills/speckit-market/SKILL.md) | Рыночная сверка спеки перед `clarify`: что рынок умеет по этой функции, чем заказ расходится с практикой, какие вопросы задать |
| [ah-log-inventory](../../payload/.agents/skills/ah-log-inventory/SKILL.md) | Инвентаризация реестров сообщений: журналы, ошибки, словари интерфейса и `messages.env` - выгрузка, разбор по группам необходимости и уровню, удаление шума |
| [ah-docs-text](../../payload/.agents/skills/ah-docs-text/SKILL.md) | Правила письма docs / комментарии / сообщения; механический слой реестров текста - Vale (`HumanizedText`, [`.vale.ini`](../../payload/.vale.ini)), гейт - [`vale-lint.py`](../../payload/.harness/scripts/check/vale-lint.py); документы, коммиты и публикации Vale не читает. Скиллы, `.specify/` и `specs/` под правила не попадают - это машинный текст |
| [ah-code-docs](../../payload/.agents/skills/ah-code-docs/SKILL.md) | XML-doc, JSDoc и TSDoc: контракт, границы и условия результата по коду; механический слой - гейт [`check-comments.py`](../../payload/.harness/scripts/check/check-comments.py) |
