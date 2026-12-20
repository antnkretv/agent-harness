Сработал триггер конвейера ah-develop-issue: обработай событие и доведи его до ответа, правки или Ready.
Событие: ${EventKind}. Цель: ${EventTarget} ${EventRef}, номер для команд - ${EventNumber}.

Действуй по `.agents/skills/ah-develop-issue/SKILL.md` (разделы `pr-event` и `issue-event`) и промптам шагов
`.harness/kit/prompts/steps/review/review.md` (раздел `review-comments`) и
`.harness/kit/prompts/steps/merge/ready.md`. Получи структуру конвейера командой
`./.harness/hooks/python.cmd .harness/kit/scripts/pipeline/pipeline-run.py plan change`.

## Событие

- `note` - комментарий к запросу слияния (цель `change`) или к задаче (цель `issue`);
- `review` - ревью или реплика ревью на запросе слияния;
- `round` - закончился круг ревью на запросе слияния, который ведет конвейер.

Рабочая копия - клон репозитория на ветке открытого запроса или на выделенной ветке задачи. Веткой и
worktree управляет обвязка: другую ветку не создавай. На закрытый запрос и запрос из другого
репозитория отвечай без правок.

## Инструменты события

Скрипты `forge.py`, `tracker.py` и `text_templates.py` описаны ниже. Команды `forge.py`:

- `change <номер>` - запрос JSON: состояние, черновик, метки, ветки, голова;
- `notes <номер>` - комментарии запроса JSON, `reviews <номер>` - ревью JSON: состояние, коммит,
  автор, тело вердикта;
- `comment <номер> --body <файл>`, `label <номер> --add|--remove <метка>`;
- `request-review <номер>` - метка круга ревью, `ready <номер>` - перевод из Draft в Ready;
- `checks <SHA>` - строки `состояние<TAB>имя<TAB>адрес`, `job-log <адрес>` - хвост журнала задания CI.

Команды `tracker.py`: `issue <ключ>`, `notes <ключ>`, `comment <ключ> --body <файл>`,
`create --title <заголовок> --body <файл> --label <тип>`. Заголовок и метки задачи - по
`.harness/kit/process.md` §12.

Треды ревью - `./.harness/hooks/python.cmd .harness/kit/scripts/review/pr-threads.py`:
`list <номер> --json` показывает незакрытые треды с id, `reply <id> --body <файл> --resolve` отвечает
и закрывает тред.

Тексты собирает `text_templates.py render`:

- комментарий - `render comment/note --set NoteType=<тип> --set-file AgentReply=<файл> --commit <SHA>`,
  тип - ключ из `show comment/note`, SHA - коммит, о котором комментарий;
- ответ в треде - `render comment/thread-reply --set-file ThreadReply=<файл> --commit <SHA>`;
- задача - `render issue/task --set-file IssueText=-` из заготовки `form IssueText`.

Номер запроса за веткой записывает конвейер.

## Порядок

- Перечитай задачу и все комментарии. Вопрос человека без ответа не оставляй.
- `note`: только ответ. Ветку не заводи и запрос не открывай, будь задача свободной или взятой.
- `review`: разбери замечания ревьюера и поправь код в ветке запроса. Разобранное замечание закрой
  ответом в треде и resolve. Непринятое замечание оставь открытым с ответом, почему: решает человек.
- `round`: веди запрос ${EventRef} до Ready. Прочитай вердикты круга (`reviews`), `checks` головы и
  треды. Запрос правок разбери по `review-comments`, выполни план, запушь одним пушем и запроси круг
  (`request-review`). Когда условия `processes.merge.steps[ready].readiness` выполнены, переведи
  запрос в Ready (`ready`). Идущие проверки дождись: повторяй `checks <SHA головы>` с паузой
  `./.harness/hooks/python.cmd -c "import time; time.sleep(60)"`. Круг без вердикта - локальный
  резерв по skill ah-review-pr. Бюджет состоявшихся кругов исчерпан - напиши в запросе, что нужен человек, и
  остановись.
- Упала проверка: читай `checks` и `job-log` каждого упавшего задания. Падение в задании, чей вход
  дифф не трогает, проверь на базе только командой упавшего шага в отдельном detached worktree: на коммитах
  базы `check` не запускается. Повторилось на базе - это попутная находка по
  `.agents/rules/ah-pr-scope.md`, а не регрессия запроса. Причину называй по строке журнала и
  коду, который ее дает: повторный прогон без правки ее не доказывает.

## Запреты

- Код правь только на событиях `review` и `round`, в Ready переводи только на `round`.
- Метку `processes.merge.steps[merge].handoff.label` не ставь, чужого исполнителя задачи не снимай.
