---
# Контракт шага review/round: круг ревью. Каждого проверяющего ведет отдельный субагент роли reviewer, только чтение. Общая часть - src/engine/prompts/.
id: review/round
report:
  verdict:  {type: "enum[approve, changes, blocked]", description: "Итог круга - changes, если хоть один проверяющий просит правок"}
  verdicts: {type: "map[string, enum[approve, changes, blocked]]", description: Вердикт каждого проверяющего}
  body:     {type: string, description: Текст отзыва для шаблона review/verdict}
  findings: {type: "list[Finding]", description: Построчные находки с проверяющим в поле rule}
---

## Цель

Проверить голову PR каждым проверяющим и вынести вердикт по схеме.

## Входы

- `diff` - дифф PR; следующий круг проверяющего смотрит разницу с прошлой проверенной головой
- `requirements` - список требований задачи и ее текст
- `rules` - правила проекта по путям диффа; их сверяет проверяющий project-rules
- `reviewers` - промпты проверяющих code, requirements, architecture, project-rules

## Как закончить

Агент не коммитит и git на запись не трогает. `ah workflow report <attempt>` после отчетов всех субагентов-проверяющих той же попытки.
