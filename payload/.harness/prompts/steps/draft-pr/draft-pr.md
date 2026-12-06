# draft-pr

1. Push branch и открой draft PR в базу задачи: ее называет инструкция шага и поле `base` вывода
   `task-worktree.py start`, без флага входа `--base` это `{{git.baseBranch}}` (хотфикс - в `{{git.releaseBranch}}`). Описание начни с заготовки формы
   `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py form ChangeBody --out <файл>` и собери командой
   `./.harness/hooks/python.cmd .harness/kit/scripts/text_templates.py render change/description --set-file ChangeBody=<файл> --session <id> --out <файл>`:
   разделы заполняешь по [`.harness/kit/CONTRIBUTING.md` §3](../../../CONTRIBUTING.md#3-pull-requests), разметку формы
   соблюдаешь по [`templates.md`]({{harness.docs}}/templates.md#где-лежат), а затраты разработки команда подставит сама. С issue добавь
   {{#if module:tracker/jira}}`--issue PROJ-123` (строка `Closes PROJ-123`), а если приемка задачи продолжается после этого PR - `--refs PROJ-123`.
   Задачу закрывает задание закрытия после мержа в базовую ветку.{{else}}`--issue N` (строка `Closes #N`), а если приемка задачи продолжается после этого PR - `--refs N`.{{/if}}
   Правленое описание собери той же командой с `--change <PR>` из заполненной заготовки: сохрани файл
   заготовки или возьми новую и перенеси в слоты разделы опубликованного описания. `--issue` и `--refs` оставь,
   только если меняешь связи с задачей: что команда переносит из опубликованного описания, называет
   [`templates.md`]({{harness.docs}}/templates.md#тексты-агента).
   Описание публикуй без правок: новое - при открытии PR, правленое - коннектором поставщика кода или
   командой `./.harness/hooks/python.cmd .harness/kit/lib/forge.py edit-change <PR> --body-file <файл>`.
   Без коннектора PR открывает команда `./.harness/hooks/python.cmd .harness/kit/lib/forge.py open-change --head <ветка> --base <база> --title "<заголовок>" --body-file <файл> --draft`.
   Заголовок - по [`.harness/kit/CONTRIBUTING.md` §3](../../../CONTRIBUTING.md#3-pull-requests); после смены
   заголовка коммита его меняет `forge.py edit-change <PR> --title "<заголовок>"`, с `--body-file` или без.
2. **Номер PR.** Регистрировать PR не нужно: номер PR за веткой конвейер запишет сам, а PR trailer
   следующим commits поставит `commit-msg`.

Если PR уже существует, переиспользуй его. Не переписывай первые commits ради
trailer. Заголовок и commits используют Conventional Commits; тело описывает результат и проверки,
а не процесс работы агента. Если строка "Условия задачи" называет проверки `none`, раздел "Проверки" описания
начни строкой "Проверки отключены флагом человека".
