# draft-pr

1. **Ветка и база.** Запушь ветку. PR откроется в базу задачи: ее называет инструкция шага и поле
   `base` вывода `task-worktree.py start`; без флага входа `--base` это `{{git.settings.baseBranch}}`,
   у хотфикса - `{{git.settings.releaseBranch}}`. Если PR уже есть, переиспользуй его.
2. **Описание и открытие.** Заготовку описания печатает
   `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py form ChangeBody`. Заполни
   разделы по [`.harness/kit/process.md` §3](../../../process.md#3-pull-requests) с разметкой по
   [`templates.md`]({{harness.docs}}/templates.md#где-лежат) и подай заготовку в stdin
   `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py render change/description --set-file ChangeBody=-`.
   Затраты разработки команда подставит сама. С issue добавь
   {{#if module:tracker/jira}}`--issue PROJ-123` (строка `Closes PROJ-123`), а если приемка задачи продолжается после этого PR - `--refs PROJ-123`.{{else}}`--issue N` (строка `Closes #N`), а если приемка задачи продолжается после этого PR - `--refs N`.{{/if}}
   Вывод `render` без правок и без файла передай при открытии чернового PR коннектором поставщика кода
   или командой
   `./.harness/hooks/python.cmd .harness/kit/lib/forge.py open-change --head <ветка> --base <база> --title "<заголовок>" --body - --draft`.
3. **Правка описания.** Собери описание той же командой с `--change <PR>`, перенеся в слоты новой
   заготовки разделы опубликованного описания. `--issue` и `--refs` давай, только если меняешь связи с
   задачей: что команда переносит сама, называет
   [`templates.md`]({{harness.docs}}/templates.md#тексты-агента). Опубликуй коннектором или
   `forge.py edit-change <PR> --body -` с выводом `render` в stdin.
4. **Заголовок** - по [`.harness/kit/process.md` §3](../../../process.md#3-pull-requests). После смены
   заголовка коммита поменяй его `forge.py edit-change <PR> --title "<заголовок>"`, с `--body` или без.
   Коммиты идут по шаблону `commit/title`. Тело PR и коммитов описывает результат и проверки, а не
   процесс работы агента.
5. **Номер PR** регистрировать не нужно: конвейер запишет его за веткой, а трейлер `PR` следующим
   коммитам поставит `commit-msg`. Первые коммиты ради трейлера не переписывай.
