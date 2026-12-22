---
# Контракт шага accept/brief: подготовить человека к приемке. Общая часть - src/engine/prompts/.
id: accept/brief
report:
  summary:  {type: string, description: Что сделано в задаче, коротко}
  criteria: {type: list, items: {requirement: int, check: string}, description: Что проверить по каждому открытому требованию}
  run:      {type: string, description: Как запустить проект и где взять ветку}
---

## Цель

Дать человеку все для приемки: что сделано, что проверить по каждому требованию и как запустить.

## Входы

- `requirements` - требования запуска
- `diff` - дифф ветки задачи от базы
- `rules` - правила проекта по путям диффа

## Как закончить

Агент передает человеку текст по отчету и сдает отчет `ah workflow report <attempt>`. Человек отвечает находками или командой `ah workflow accept`.
