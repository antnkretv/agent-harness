---
# Контракт шага develop/fix: закрыть находки вердикта ревью. Общая часть - src/engine/prompts/.
id: develop/fix
report:
  common: [requirements, conflicts, commit]
  findings: {type: list, items: {id: string, resolution: "enum[fixed, rejected]", reason: string, evidence: "list[Evidence]", thread: string, body: string}, description: "Ответ на каждую находку; thread и body - id треда и текст ответа в него, пусто у находки без треда"}   # вывод: поля thread и body
  registry: {type: list, items: {id: string, file: string, change: "enum[added, changed, removed]"}, description: "Строки реестра требований, которые задевает дифф шага; пусто без методологии с реестром, их сверяет гейт methodology/requirements-registry, если он включен"}
---

## Цель

Закрыть находки прошлого круга ревью.

## Входы

- `findings` - находки вердикта ревью и тредов PR
- `diff` - разница с прошлой проверенной головой
- `rules` - правила проекта по путям диффа

## Как закончить

Агент не коммитит и git на запись не трогает: правки остаются в рабочей копии задачи, коммит по полю `commit` отчета делает шаг `fix-commit`. Затем `ah workflow report <attempt>`; ответы в тредах из thread и body публикует шаг reply.
