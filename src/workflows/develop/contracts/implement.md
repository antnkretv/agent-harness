---
# Контракт шага develop/implement. Общая часть - src/engine/prompts/.
id: develop/implement
report:
  common: [requirements, conflicts, commit]   # общие поля step-report: статус и свидетельство каждого требования, новые расхождения правил, поля коммита
  commands: {type: "list[string]", description: "Выполненные команды проверки, их сверяет agents/evidence-commands, если гейт включен"}
  registry: {type: list, items: {id: string, file: string, change: "enum[added, changed, removed]"}, description: "Строки реестра требований, которые задевает дифф шага; пусто без методологии с реестром, их сверяет гейт methodology/requirements-registry, если он включен"}
---

## Цель

Написать код по требованиям в области шага.

## Входы

- `requirements` - требования из отчета plan
- `rules` - правила проекта по маскам paths отчета plan и роли шага
- `procedure` - промпт процедуры implement методологии, если план строила она
- `skill` - SKILL.md скилла проекта из входного параметра skill
- `parallel` - входной параметр parallel - при больше 0 сессия координирует субагентов

## Вопросы человеку

Отложить или снять требование агент только предлагает полем propose.

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает шаг `implement-commit`. Затем `ah workflow report <attempt>`.
