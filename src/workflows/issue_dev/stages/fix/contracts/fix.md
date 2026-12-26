---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.fix/fix
report:
  common: [requirements, conflicts, commit]
  findings: {type: list, items: {id: string, resolution: "enum[fixed, rejected]", reason: string, evidence: "list[Evidence]", thread: string, body: string}, description: "Ответы, id - номер находки во входе"}   # вывод: поля thread и body
---

## Цель

Закрыть находки вердикта.

`id` находки - ее порядковый номер во входе `findings`, с 1. В `thread` и `body` - id треда и текст ответа в него, у находки без треда они пусты.

## Входы

- `findings` - находки вердикта, при круге в CI и тредов PR
- `diff` - разница с прошлой проверенной головой
- `parallel` - при значении больше 0 сессия координирует субагентов
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает комплект. Правок и незаконченного слияния нет - поле можно пропустить. Затем `ah workflow report <attempt>`. Ответы в треды из полей `thread` и `body` публикует комплект.
