---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.implement/procedure
report:
  common: [requirements, added, conflicts, commit]   # added - новые требования из замечаний missed
  commands: {type: "list[string]", description: "Выполненные команды проверки, их сверяет agents/evidence-commands, если гейт включен"}
  findings: {type: list, items: {quote: string, kind: "enum[missed, defect, question, outside]", requirement: int, answer: string, evidence: "list[Evidence]"}, description: "Каждое замечание человека из feedback: дословная цитата, вид, номер требования; answer - ответ на вопрос; без feedback пусто"}
  tasks:    {type: list, items: {title: string, quote: string}, description: Предложенные отдельные задачи из замечаний outside}
---

## Цель

Написать код процедурой, промпт которой приложен к заданию. Как она идет, что спрашивает и какие файлы пишет, решает она сама. Комплект принимает только отчет и дифф.

Замечания человека к изменению процедура разбирает так же, а отчет называет вид каждого: `missed` - новое требование в поле `added` и правка, `defect` - правка, `question` - ответ в поле `answer`, `outside` - отдельная задача в поле `tasks`.

## Входы

- `task` - текст задачи
- `requirements` - требования запуска
- `plan` - текст плана или путь к нему; пусто, если плана не строили
- `feedback` - замечания человека к изменению, при первом заходе пусто
- `rules` - правила проекта по затронутым путям и роли шага
- `skill` - SKILL.md скилла проекта, если запуск назвал его флагом `--skill`

## Вопросы человеку

Вопросы задает процедура, ответ на них - сообщение человека в сессии. Отложить или снять требование агент только предлагает полем propose.

## Как закончить

Агент не коммитит и git на запись не трогает, даже если процедура это предлагает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Затем `ah workflow report <attempt>`.
