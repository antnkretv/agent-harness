---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.accept/brief
report:
  summary:  {type: string, description: Что принимает человек и что уже сделано, коротко}
  criteria: {type: list, items: {requirement: int, check: string}, description: Что проверить по каждому открытому требованию}
  run:      {type: string, description: "Как запустить проект и где взять ветку; пусто, если запускать нечего"}
---

## Цель

Дать человеку все для приемки предмета `subject`: что сделано, что проверить по каждому требованию и как запустить.

## Входы

- `subject` - что принимает человек
- `requirements` - требования запуска
- `diff` - дифф ветки задачи от базы, если он уже есть
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает. Человеку он передает текст по отчету и сдает отчет `ah workflow report <attempt>`. Человек отвечает замечаниями или командой `ah workflow accept`.
