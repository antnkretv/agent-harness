---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.plan/procedure
report:
  requirements: {type: "list[Requirement]", description: "Требования с номером, дословной цитатой задачи или ответа человека и формулировкой"}
  context:      {type: "list[string]", description: "Дословные строки задачи, которые не требование, а контекст"}
  paths:        {type: "list[string]", description: "Затронутые пути - маски, по ним отбираются правила проекта для работы над кодом"}
  tests:        {type: "list[string]", description: Совет по видам тестирования из настройки tests; набор решает человек флагом --tests}
  plan:         {type: string, description: План или путь к нему}
  findings:     {type: list, items: {quote: string, kind: "enum[missed, defect, question, outside]", requirement: int, answer: string, evidence: "list[Evidence]"}, description: "Каждое замечание человека из feedback: дословная цитата, вид, номер требования; answer - ответ на вопрос; без feedback пусто"}
  tasks:        {type: list, items: {title: string, quote: string}, description: Предложенные отдельные задачи из замечаний outside}
---

## Цель

Построить план задачи процедурой, промпт которой приложен к заданию. Как она идет, что спрашивает и какие файлы пишет, решает она сама. Комплект принимает только отчет.

## Входы

- `issue` - текст задачи трекера или задача текстом из сообщения человека
- `feedback` - замечания человека к прошлому плану, при первом заходе пусто
- `rules` - правила и скиллы проекта по реестру для роли и путей шага

## Вопросы человеку

Вопросы задает процедура, ответ на них - сообщение человека в сессии.

## Как закончить

Агент не коммитит и git на запись не трогает, даже если процедура это предлагает. Когда процедура дошла до готового плана, агент собирает отчет по ее итогу и сдает его `ah workflow report <attempt>`.
