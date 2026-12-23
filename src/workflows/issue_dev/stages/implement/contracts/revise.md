---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.implement/revise
report:
  common: [requirements, added, conflicts, commit]   # added - новые требования из замечаний missed
  findings: {type: list, items: {quote: string, kind: "enum[missed, defect, question, outside]", requirement: int, answer: string, evidence: "list[Evidence]"}, description: "Каждое замечание человека: дословная цитата, вид, номер требования; answer - ответ на вопрос"}
  tasks:    {type: list, items: {title: string, quote: string}, description: Предложенные отдельные задачи из замечаний outside}
---

## Цель

Разобрать каждое замечание человека к изменению по его виду:

- `missed` - случай, которого нет в постановке: сначала новое требование в поле `added` с дословной цитатой ответа, затем правка;
- `defect` - нарушение существующего требования: правка;
- `question` - вопрос без замечания: ответ в поле `answer`, без правки;
- `outside` - вне задачи: предложение отдельной задачи в поле `tasks`, решает человек.

## Входы

- `feedback` - ответ человека
- `requirements` - требования запуска
- `plan-text` - текст плана или путь к нему; пусто, если плана не строили
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Затем `ah workflow report <attempt>`. При пустом диффе коммита нет.
