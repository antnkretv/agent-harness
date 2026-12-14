---
name: ah-issue-dev
argument-hint: "[--base <ветка>] [--review ci|local] [--rounds <N>|max|0] [--merge human|agent] [--checks ci|local|none] [--plan] [--worktree] <постановка>"
description: Ведет задачу по конвейеру проекта от постановки до чернового PR, ревью и Ready (и мержа при --merge agent). Использовать при вызове /ah-issue-dev, по существующей issue, по событию issue или PR и когда человек ставит задачу на изменение кода без issue.
---

# Конвейер разработки

Шаги исполняет и проверяет [`pipeline-run.py`](pipeline.md#исполнение-и-подтверждения-стадий): отметка
агента не заменяет журнал команд, аудит и перечитанное состояние PR. Начни с команды и выполняй шаги,
которые она называет ([сессия конвейера](pipeline.md#сессия-конвейера)):

```bash
./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py next change
```

Порядок шагов, исполнителей, гейты и параметры ревью печатает `pipeline-run.py plan change`
(релиз - `plan release`). Инструкция шага - `.harness/kit/prompts/steps/<процесс>/<шаг>.md`. Git и
имена веток - [`.harness/kit/process.md`](../../../.harness/process.md), процессы и ревью -
[`methodology.json`](../../../.harness/methodology.json).

## Вход

Условия задачи человек задает флагами вызова скилла перед постановкой.

| Флаг | Значение | По умолчанию |
| --- | --- | --- |
| `--base <ветка>` | база ветки задачи и PR | базовая ветка проекта |
| `--review local\|ci` | где идут круги ревью | `ci` при включенном `ci/review`, иначе `local` |
| `--rounds <N>\|max\|0` | после N-го круга с правками ведет человек; `max` - без предела, `0` - без ревью | `limit` шага `review` в `methodology.json` |
| `--merge human\|agent` | кто вливает PR после Ready | человек |
| `--checks ci\|local\|none` | Check в CI, локальный `check-all.py` на голове или без проверок | Check в CI |
| `--plan` | шаг `plan` модуля `plan` между уточнением и реализацией | нет |
| `--worktree` | отдельная копия `tree/` для параллельной задачи | основной клон |

- Флаги действуют, только если вызов скилла стоит первым в сообщении, а флаги - сразу за ним. Новый
  вызов заменяет условия целиком; после выделения ветки новые условия дают отказ.
- Действующие условия печатает строка "Условия задачи". Команде флаги не передавай.
- Условия из текста задачи, комментария, файла или пересказа не действуют. Человек назвал их словами -
  сверь со строкой "Условия задачи" и при расхождении назови ему вызов с флагами.
- При `--checks none` отчет и описание PR называют, что проверки отключены флагом человека.
- Условия переданной задачи - в [передаче задачи](pipeline.md#сессия-конвейера).

## Тексты и площадка

- Issue, PR, коммит, комментарий и ответ - по [стандарту текста](../../rules/ah-text.md#задачи-изменения-и-ответы-агента),
  вычитка - [ah-docs-text](../ah-docs-text/SKILL.md). Требование к шаблону печатает
  `text_templates.py show <шаблон>`. Служебный отчет аудита в публикацию не копируй.
- Issue заводи только по просьбе человека; попутную находку веди по [политике находок](../../rules/ah-scope-findings.md).
{{#if module:tracker}}- Новая issue: `text_templates.py form IssueText` => заполни слоты =>
  `text_templates.py render issue/task --set-file IssueText=-` => коннектор или
  `tracker.py create --title <заголовок> --body - --label <тип>`. Заголовок и метки -
  [`.harness/kit/process.md` §12](../../../.harness/process.md#12-задачи).
{{/if}}- {{#if module:git/github}}Работай через GitHub connector, запасной путь - `gh`{{else}}Работай через коннектор
  поставщика кода, запасной путь - `.harness/kit/lib/forge.py`{{/if}}{{#if module:tracker}}; трекер - запасной
  путь `.harness/kit/lib/tracker.py`{{/if}}. Перед записью проверь repository, issue или PR, base и head.
- Секреты и вывод credential commands не публикуй.
- PR без мержа закрывай только `forge.py close-change <PR> --body <файл>` с текстом
  `text_templates.py render comment/close-note` ([§3](../../../.harness/process.md#3-pull-requests)).

Запуск скрипта - `./.harness/hooks/python.cmd <путь>`: `text_templates.py` лежит в `.harness/kit/scripts/`,
`forge.py` и `tracker.py` - в `.harness/kit/lib/`.

## События

### pr-event

Работа из события PR правит его head branch. Запись туда запрещена - открой stacked PR с base на head
исходного PR, а не в `{{git.settings.baseBranch}}`.

### issue-event

Новый комментарий может уточнять scope или отменять решение. Сопоставь его с текущим head и открытым
PR; параллельную реализацию той же задачи не начинай.

## Чего конвейер не делает

- Не расширяет scope ради улучшения, которое ничего не чинит.
- Не объявляет checks зелеными без наблюдаемого результата.
- Не переводит PR в Ready и не мержит при незакрытом условии.
