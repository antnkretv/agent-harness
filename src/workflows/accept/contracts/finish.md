---
# Контракт шага accept/finish: упрощение и самопроверка по итогу приемки, один раз. Общая часть - src/engine/prompts/.
id: accept/finish
report:
  common: [commit]
  answers: {type: "map[string, list]", items: {finding: string, resolution: "enum[fixed, rejected]", reason: string}, description: Ответ на каждую строку отчета каждого проверяющего}
  change:  {type: map, items: {title: string, slots: "map[string, string]"}, description: Заголовок PR по шаблону git commit-title и слоты шаблона git/change-body по всем требованиям и диффу ветки}
  squash:  {type: CommitFields, description: "Поля схлопнутого коммита: без PR - по диффу ветки от базы, при открытом PR - по диффу приемки"}
---

## Цель

Провести проверяющих упрощения и самопроверки по диффу приемки, ответить на каждую находку, подготовить слоты тела PR и поля схлопнутого коммита.

## Входы

- `diff` - дифф от головы на входе в приемку, его смотрят проверяющие
- `branch-diff` - дифф ветки от базы для слотов PR и коммита
- `reviewers` - промпты проверяющих reuse, simplification, efficiency, edit-level, tests, self-check workflow develop - каждого ведет отдельный субагент
- `requirements` - требования запуска с уточнениями приемки
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: коммит делает шаг `finish-commit`, схлопывание - шаг `squash`. Затем `ah workflow report <attempt>`.
