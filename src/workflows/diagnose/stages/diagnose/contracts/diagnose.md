---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: diagnose.diagnose/diagnose
report:
  diagnosis: {type: string, description: Что сломалось и почему}
  evidence:  {type: list, items: {server: string, query: string, result: string}, description: Запросы к телеметрии}
  fix:       {type: bool, description: Нужна правка кода}
---

## Цель

Поставить диагноз сработавшему алерту по метрикам, журналам и трассам вокруг него.

Диагноз идет по данным, а не по догадке: в `evidence` - запросы, на которые он опирается.

## Входы

- `alert` - алерт - метки, аннотации, начало
- `issue` - задача алерта, прошлые разборы - в ее поле `comments`
- `servers` - серверы телеметрии и окружения только на чтение, их вызовы пишет прокси ah tools mcp serve

## Как закончить

Агент не коммитит и git на запись не трогает. `ah workflow report <attempt>`; диагноз в задачу пишет комплект.
