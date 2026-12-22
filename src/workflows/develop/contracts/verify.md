---
# Контракт шага develop/verify: итог требований и виды тестирования из --tests. Общая часть - src/engine/prompts/.
id: develop/verify
report:
  common: [requirements]
  scenarios: {type: list, items: {kind: string, id: string, status: "enum[passed, failed]", evidence: "list[Evidence]"}, description: Результат каждого сценария агентных видов; id - имя файла сценария}
---

## Цель

Подтвердить закрытие каждого требования и пройти выбранные виды тестирования.

## Входы

- `requirements` - список требований и их принятые свидетельства из журнала
- `tests` - виды из --tests - run идут механизмом гейта, agent ведет роль tester по сценариям
- `env` - адрес стенда из environments для вида с полем env, переменной окружения

## Вопросы человеку

Незакрытое требование агент предлагает отложить или снять полем propose; решает человек `ah workflow requirement`.

## Как закончить

Агент не коммитит и git на запись не трогает. `ah workflow report <attempt>`.
