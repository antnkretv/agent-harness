---
# Контракт шага develop/simplify: упрощение и самопроверка проверяющими, один раз на задачу; на выходе приемки те же проверяющие идут в accept/finish. Общая часть - src/engine/prompts/.
id: develop/simplify
report:
  common: [commit]
  answers: {type: "map[string, list]", items: {finding: string, resolution: "enum[fixed, rejected]", reason: string}, description: Ответ на каждую строку отчета каждого проверяющего}
  change:  {type: map, items: {title: string, slots: "map[string, string]"}, description: Заголовок PR по шаблону git commit-title и слоты шаблона git/change-body}   # вывод: заголовок и слоты PR сдает этот шаг
---

## Цель

Провести проверяющих упрощения и самопроверки, ответить на каждую их находку и подготовить слоты тела PR.

## Входы

- `diff` - дифф ветки задачи от базы
- `reviewers` - промпты проверяющих reuse, simplification, efficiency, edit-level, tests, self-check - каждого ведет отдельный субагент
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает шаг `simplify-commit`. Затем `ah workflow report <attempt>`.
