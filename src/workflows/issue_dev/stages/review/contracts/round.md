---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.review/round
report:
  verdict:  {type: "enum[approve, changes, blocked]", description: "Итог круга - changes, если хоть один проверяющий просит правок"}
  verdicts: {type: "map[string, enum[approve, changes, blocked]]", description: Вердикт каждого проверяющего}
  body:     {type: string, description: Текст отзыва для шаблона issue-dev.review/verdict}
  findings: {type: "list[Finding]", description: Построчные находки с проверяющим в поле rule}
---

## Цель

Проверить голову PR каждым проверяющим и вынести вердикт по схеме.

## Входы

- `diff` - дифф PR; следующий круг проверяющего смотрит разницу с прошлой проверенной головой
- `task` - текст задачи, его сверяет проверяющий requirements; пусто - у PR нет задачи
- `requirements` - требования запуска; у отдельного запуска этапа их нет, проверяющий сверяет `task`
- `rules` - правила проекта по путям диффа; их сверяет проверяющий project-rules
- `reviewers` - промпты проверяющих, каждого ведет отдельный субагент роли reviewer, только чтение

## Как закончить

Агент не коммитит и git на запись не трогает. `ah workflow report <attempt>` после отчетов всех субагентов-проверяющих той же попытки.
