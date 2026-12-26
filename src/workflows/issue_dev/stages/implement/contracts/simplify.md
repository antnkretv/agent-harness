---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.implement/simplify
report:
  common: [commit]
  answers: {type: "map[string, list]", items: {finding: string, resolution: "enum[fixed, rejected]", reason: string}, description: Ответы на отчеты проверяющих}
  message: {type: map, items: {title: string, slots: "map[string, string]"}, description: Заголовок и слоты тела PR}
  squash:  {type: map, description: Поля одного коммита всей ветки}
---

## Цель

Провести проверяющих упрощения и самопроверки, ответить на каждую их находку, подготовить заголовок и слоты тела PR.

Заголовок PR идет по шаблону `git` `commit-title`, слот один - `Body`, текст PR для шаблона `git/change-body`: что изменилось и зачем, по всем требованиям и диффу ветки. Шаблон проекта другой - слоты в нем, кроме `IssueLink`, `IssueKey` и `Signature`: их заполняет комплект. Поля `squash` те же, что в `commit`, но по диффу ветки от базы. В `answers` - ответ на каждую строку отчета каждого проверяющего.

## Входы

- `diff` - дифф ветки задачи от базы
- `reviewers` - промпты проверяющих, каждого ведет отдельный субагент
- `requirements` - требования запуска
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Правок и незаконченного слияния нет - поле можно пропустить. Затем `ah workflow report <attempt>`.
