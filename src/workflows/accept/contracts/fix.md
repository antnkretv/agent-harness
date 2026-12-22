---
# Контракт шага accept/fix: разобрать ответ человека на приемке. Общая часть - src/engine/prompts/.
id: accept/fix
report:
  common: [requirements, conflicts, commit]
  findings: {type: list, items: {quote: string, kind: "enum[missed, defect, question, outside]", requirement: int, answer: string, evidence: "list[Evidence]"}, description: "Каждая находка ответа человека: дословная цитата, вид, номер требования; answer - ответ на вопрос"}
  added:    {type: "list[Requirement]", description: "Новые требования из находок missed: формулировка и дословная цитата ответа"}
  tasks:    {type: list, items: {title: string, quote: string}, description: Предложенные отдельные задачи из находок outside}
---

## Цель

Разобрать каждую находку человека из ответа на приемке по ее виду:

- `missed` - случай, которого нет в постановке: сначала новое требование в поле `added` с дословной цитатой ответа, затем правка;
- `defect` - нарушение существующего требования: правка;
- `question` - вопрос без находки: ответ в поле `answer`, без правки;
- `outside` - вне задачи: предложение отдельной задачи в поле `tasks`, решает человек.

## Входы

- `reply` - ответ человека
- `requirements` - требования запуска
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: коммит по полю `commit` отчета делает шаг `fix-commit`, при пустом диффе коммита нет. Затем `ah workflow report <attempt>` и снова ожидание ответа человека.
