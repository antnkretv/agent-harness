---
# Общая часть задания - src/engine/prompts/, общие поля отчета - step-report.schema.json.
id: issue-dev.verify/verify
report:
  common: [requirements]
  scenarios: {type: list, items: {kind: string, id: string, status: "enum[passed, failed]", evidence: "list[Evidence]"}, description: Результаты сценариев}
---

## Цель

Подтвердить закрытие каждого требования и пройти выбранные виды тестирования.

Отчет дает результат каждого сценария агентных видов, `id` - имя файла сценария.

## Входы

- `requirements` - список требований и их принятые свидетельства из журнала
- `tests` - виды из --tests - run идут механизмом гейта, agent ведет роль tester по сценариям
- `environment` - стенд, на котором стоит ветка задачи, пусто - ветку никуда не ставили
- `address` - адрес стенда `environment`
- `env` - адрес стенда для вида с полем env, команде - переменной окружения `AH_URL`: `address`, а без `environment` и когда данные остались от прошлого запуска - `url` окружения

## Вопросы человеку

Незакрытое требование агент предлагает отложить или снять полем propose; решает человек `ah workflow requirement`.

## Как закончить

Агент не коммитит и git на запись не трогает. `ah workflow report <attempt>`.
