---
# Контракт шага diagnose/diagnose: диагноз алерта по телеметрии, только чтение. Общая часть - src/engine/prompts/.
id: diagnose/diagnose
report:
  diagnosis: {type: string, description: "Диагноз - что сломалось и почему, по данным, а не по догадке"}
  evidence:  {type: list, items: {server: string, query: string, result: string}, description: "Запросы к телеметрии, на которые опирается диагноз"}
  fix:       {type: bool, description: Нужна правка кода - workflow запускает develop по задаче}
---

## Цель

Поставить диагноз сработавшему алерту по метрикам, журналам и трассам вокруг него.

## Входы

- `alert` - алерт - метки, аннотации, начало
- `issue` - задача алерта с прошлыми разборами
- `servers` - серверы телеметрии и окружения только на чтение, их вызовы пишет прокси ah tools mcp serve

## Как закончить

Агент не коммитит и git на запись не трогает. `ah workflow report <attempt>`; диагноз в задачу пишет шаг report по шаблону diagnose/report.
