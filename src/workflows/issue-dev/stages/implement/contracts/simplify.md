---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.implement/simplify
report:
  common: [commit]
  answers: {type: "map[string, list]", items: {finding: string, resolution: "enum[fixed, rejected]", reason: string}, description: Ответ на каждую строку отчета каждого проверяющего}
  message: {type: map, items: {title: string, slots: "map[string, string]"}, description: Заголовок PR по шаблону git commit-title и слоты шаблона git/change-body по всем требованиям и диффу ветки}
  squash:  {type: map, description: Поля одного коммита по диффу ветки от базы - те же, что в commit}
---

## Цель

Провести проверяющих упрощения и самопроверки, ответить на каждую их находку, подготовить заголовок и слоты тела PR.

## Входы

- `diff` - дифф ветки задачи от базы
- `reviewers` - промпты проверяющих, каждого ведет отдельный субагент
- `requirements` - требования запуска
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Затем `ah workflow report <attempt>`.
