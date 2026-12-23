---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.ready/ready
report:
  common: [commit]
  findings: {type: list, items: {id: string, resolution: "enum[fixed, rejected]", reason: string, evidence: "list[Evidence]"}, description: Ответ на каждую находку гейта}
  threads:  {type: list, items: {thread: string, answer: string}, description: Ответ на каждый тред}
  advice:   {type: list, items: {advice: string, files: "list[string]"}, description: Принятый совет и файлы, которыми он закрыт}
---

## Цель

Довести PR до готовности: все гейты checks по полному диффу зелены, треды отвечены, принятые советы закрыты.

## Входы

- `findings` - находки гейтов checks по полному диффу PR; при checks=ci - итог задания CI, при none - пропуск с записью в журнал
- `threads` - неотвеченные треды PR после последнего комментария участника
- `advice` - советы: находки, с которыми круг ревью одобрил PR

## Как закончить

Находку агент чинит без нового круга ревью; мерж такой головы делает человек. Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Затем `ah workflow report <attempt>`.
