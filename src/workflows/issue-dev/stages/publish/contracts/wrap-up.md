---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.publish/wrap-up
report:
  common: [commit]
  answers: {type: "map[string, list]", items: {finding: string, resolution: "enum[fixed, rejected]", reason: string}, description: Ответ на каждую строку отчета каждого проверяющего}
  message: {type: map, items: {title: string, slots: "map[string, string]"}, description: Заголовок PR по шаблону git commit-title и слоты шаблона git/change-body по всем требованиям и диффу ветки}
  squash:  {type: map, description: Поля одного коммита по диффу ветки от базы - те же, что в commit}
---

## Цель

Провести проверяющих упрощения и самопроверки по диффу правок человека, ответить на каждую находку, подготовить заголовок и слоты тела PR и поля одного коммита.

## Входы

- `diff` - дифф от головы `since` до правок человека, его смотрят проверяющие
- `branch-diff` - дифф ветки от базы для слотов PR и коммита
- `reviewers` - промпты проверяющих, каждого ведет отдельный субагент
- `requirements` - требования запуска с уточнениями человека
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Затем `ah workflow report <attempt>`.
