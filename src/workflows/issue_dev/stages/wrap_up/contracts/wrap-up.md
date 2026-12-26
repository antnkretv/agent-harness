---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.wrap-up/wrap-up
report:
  common: [commit]
  answers: {type: "map[string, list]", items: {finding: string, resolution: "enum[fixed, rejected]", reason: string}, description: Ответы на отчеты проверяющих}
  message: {type: map, items: {title: string, slots: "map[string, string]"}, description: Заголовок и слоты тела PR}
  squash:  {type: map, description: Поля одного коммита всей ветки}
---

## Цель

Провести проверяющих упрощения и самопроверки по диффу правок человека, ответить на каждую находку, подготовить заголовок и слоты тела PR и поля одного коммита.

Заголовок PR идет по шаблону `git` `commit-title`, слоты - по шаблону `git/change-body`, по всем требованиям и диффу ветки. Поля `squash` те же, что в `commit`, но по диффу ветки от базы. В `answers` - ответ на каждую строку отчета каждого проверяющего.

## Входы

- `diff` - дифф от головы `since` до правок человека, его смотрят проверяющие
- `branch-diff` - дифф ветки от базы для слотов PR и коммита
- `reviewers` - промпты проверяющих, каждого ведет отдельный субагент
- `requirements` - требования запуска с уточнениями человека
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Правок и незаконченного слияния нет - поле можно пропустить. Затем `ah workflow report <attempt>`.
