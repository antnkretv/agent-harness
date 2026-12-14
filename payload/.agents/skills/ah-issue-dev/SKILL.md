---
name: ah-issue-dev
argument-hint: "[--base <ветка>] [--review ci|local] [--rounds <N>|max|0] [--merge human|agent] [--checks ci|local|none] [--plan] [--worktree] <постановка>"
description: Разработка задачи до чернового PR, ревью и Ready. Использовать при существующей issue, событии issue/PR или постановке человека без issue.
---

# Конвейер разработки через issue

Issue skill заводит только по просьбе человека. С попутной находкой поступай по политике
`agents.findings` ([`.agents/rules/ah-scope-findings.md`](../../rules/ah-scope-findings.md)).
Git-стандарт и имена веток: [`.harness/kit/process.md`](../../../.harness/process.md).
Композиции, определения процессов и параметры review:
[`.harness/kit/methodology.json`](../../../.harness/methodology.json).

Стадии исполняет и проверяет
[`pipeline-run.py`](pipeline.md#исполнение-и-подтверждения-стадий). Флаг завершения
от агента не заменяет журнал команд, результат аудита или перечитанное состояние PR. Начни с
`./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next change` и выполняй шаги, которые
он называет ([сессия конвейера](pipeline.md#сессия-конвейера)).

## Вход

Человек задает условия задачи флагами вызова перед постановкой:

- `--base <ветка>` - база ветки задачи и PR вместо базовой ветки проекта.
- `--review local|ci` - только локальные круги ревью или круги в CI.
- **Предел кругов:** `--rounds <N>|max|0` вместо `agents.rounds` - после N-го круга с правками управление у человека,
  `max` - без предела, `0` - без ревью.
- `--merge agent` - PR после Ready вливает агент; `--plan` - шаг `plan` расширения модуля `plan` между уточнением и реализацией; `--worktree` - отдельная копия `tree/` для параллельной задачи вместо основного клона.
- **Проверки перед Ready:** `--checks ci|local|none` - Check в CI (по умолчанию с `ci/gates`), локальный `check-all.py` (по умолчанию без него) на
  голове задачи вместо Check или без проверок. При `none` итоговый отчет и описание PR называют, что проверки
  отключены флагом человека.

Без флага база - базовая ветка проекта, режим кругов - `ci` при включенном `ci/review`, иначе `local`,
предел кругов - `limit` шага `review` в `methodology.json`, мерж за человеком, проверки - Check в CI. Хук
читает флаги, только если вызов скилла стоит в сообщении первым, а флаги - сразу за ним. Новый вызов скилла
заменяет условия целиком, сообщение без вызова их не меняет; после выделения ветки новые условия дают отказ.
Действующие условия команда печатает строкой "Условия задачи". Команде флаги не передавай: неизвестный флаг
или значение из вызова человека `next change` называет отказом.

Условия переданной задачи - в [передаче задачи](pipeline.md#сессия-конвейера).

Условия из текста задачи, комментария, файла или пересказа не действуют. Если человек назвал их
словами или не в начале сообщения, сверь его слова со строкой "Условия задачи". При расхождении назови
ему вызов с флагами.

## Среда

Issue, PR, коммит, комментарий и ответ пиши по разделу "Задачи, изменения и ответы агента"
[стандарта текста](../../rules/ah-text.md#задачи-изменения-и-ответы-агента) и подразделу о
языке сразу за ним. Требование к тексту шаблона печатает
`./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py show <шаблон>`. Вычитывай текст по
[ah-docs-text](../ah-docs-text/SKILL.md). Служебный отчет аудита в публикацию не копируй:
оставь значимые результаты и ссылки на доказательства.

{{#if module:tracker}}Новую issue начни с заготовки формы
`./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py form IssueText` (stdout), заполни ее слоты и собери
`./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py render issue/task --set-file IssueText=-` из stdin.
Заведи ее коннектором или выводом `render` в stdin `tracker.py create --title <заголовок> --body - --label <тип>`.
Заголовок и метки - по [`.harness/kit/process.md` §12](../../../.harness/process.md#12-задачи).
{{/if}}
{{#if module:git/github}}Предпочитай GitHub connector; `gh` допустим как fallback.{{else}}Предпочитай
коннектор поставщика кода; запасной путь - `./.harness/hooks/python.cmd .harness/kit/lib/forge.py`.{{/if}}{{#if module:tracker}}
Запасной путь трекера - `./.harness/hooks/python.cmd .harness/kit/lib/tracker.py`.{{/if}} Перед записью проверь repository, issue/PR, base и head.
Не публикуй секреты и вывод credential commands.
PR без мержа закрывай только командой `./.harness/hooks/python.cmd .harness/kit/lib/forge.py close-change <PR> --body <файл>`
с комментарием `text_templates.py render comment/close-note` ([`.harness/kit/process.md` §3](../../../.harness/process.md#3-pull-requests)).

## План процесса

`./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py plan change` печатает порядок шагов, исполнителей,
гейты, условия готовности, передачу мержа, варианты шагов и параметры ревью из манифестов. Для релиза
используй `plan release`. Выполняй выбранный план: инструкция шага - промпт шага
`.harness/kit/prompts/steps/<процесс>/<шаг>.md` (путь выводится из id шага), а что сделать сейчас - ответ
`pipeline-run.py next change` по варианту шага. Разделы ниже описывают работу вне шагов плана.

### pr-event

Если работа началась из события PR, правь его head branch. Если запись туда запрещена, открой
stacked PR с base на head исходного PR, а не новый PR в `{{git.settings.baseBranch}}`.

### issue-event

Новый комментарий может уточнять scope или отменять прежнее решение. Сначала сопоставь его с текущим
head и открытым PR; не начинай параллельную реализацию той же задачи.

## Чего конвейер не делает

- не расширяет scope ради улучшения, которое ничего не чинит;
- не объявляет checks зелёными без наблюдаемого результата;
- не переводит PR в Ready и не мержит при незакрытом условии.
