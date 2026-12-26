---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.ready/ready
report:
  common: [commit]
  findings: {type: list, items: {id: string, resolution: "enum[fixed, rejected]", reason: string, evidence: "list[Evidence]"}, description: Ответ на каждую находку гейта}
  threads:  {type: list, items: {thread: string, answer: string}, description: Ответ на каждый тред}
  advice:   {type: list, items: {advice: string, files: "list[string]"}, description: Принятые советы и файлы с правкой}
---

## Цель

Довести изменение до готовности: конфликты с базой разобраны, все гейты checks по полному диффу зелены, треды отвечены, принятые советы закрыты.

## Входы

- `findings` - находки гейтов checks по полному диффу ветки; при `checks: ci` - итог задания CI, при `checks: none` - пусто
- `threads` - неотвеченные треды PR после последнего комментария участника, пусто - тредов или PR еще нет
- `advice` - советы: находки, с которыми круг ревью одобрил изменение
- `conflicts` - файлы с конфликтом слияния базы в ветку, пусто - конфликта нет

## Как закончить

Находку и конфликт агент чинит в этом же шаге. Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Затем `ah workflow report <attempt>`.
