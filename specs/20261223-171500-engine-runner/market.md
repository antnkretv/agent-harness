# Рыночная сверка: движок 2.0

**Спека:** [spec.md](spec.md) - **Дата среза:** 2026-12-23 - **Контуры:** внутренний + внешний

## Кого сравнивали

Исполнители с возобновлением: Argo Workflows - шаги в YAML с условиями, Temporal - эталон продолжения после обрыва, LangGraph - шаги агента с остановкой на человеке, GitHub Actions - выражения и итог шага. Источники - документация в репозиториях проектов. Внутренний контур: принятые [ADR](../../docs/maintainers/adr/README.md), их решения не оспариваются.

## Сравнение по осям

| Ось | Argo Workflows | Temporal | LangGraph | GitHub Actions | Заказ (спека) |
| --- | --- | --- | --- | --- | --- |
| Обрыв шага | - | Шаг повторяется, ему советуют выдерживать повтор ([activity](https://github.com/temporalio/documentation/blob/main/docs/encyclopedia/activities/activity-definition.mdx)) | Узел идет с начала, действия до остановки выдерживают повтор ([interrupts](https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/interrupts.mdx)) | - | Шаг повторяется |
| Правка определения посреди запуска | Запуск хранит копию `storedWorkflowTemplateSpec` ([fields](https://github.com/argoproj/argo-workflows/blob/main/docs/fields.md)) | Правка кода требует версий ([definition](https://github.com/temporalio/documentation/blob/main/docs/encyclopedia/workflow/workflow-definition.mdx)) | - | - | Порядок и `with` по снимку, пределы и гейты новые |
| Выход пропущенного шага | Значений нет, подстановка дает пустую строку ([depends](https://github.com/argoproj/argo-workflows/blob/main/docs/enhanced-depends-logic.md)) | - | - | Итог `skipped` ([contexts](https://github.com/github/docs/blob/main/content/actions/reference/workflows-and-actions/contexts.md)) | `null` |

## Расхождения

**MD-01. Правка пределов и гейтов действует на идущий запуск. Вердикт: заказ.**
Практика: Argo ведет запуск по копии определения. Заказ: FR-034, по копии идут только порядок, вставки и `with`. Разница: два вызова одного запуска могут взять разные пределы.
Цена: по конфигу начала запуска нельзя судить о его конце. Взамен запуск, который остановил неверный гейт, чинят правкой конфига, а не начинают заново.

## Требования-кандидаты

Нет.

## Осознанные отклонения

| Расхождение | Отклонение | Основание |
| --- | --- | --- |
| MD-01 | Конфиг вне `workflows.<имя>` читается заново | `resume` после правки гейта или предела - обычный выход из `blocked` |

## Очередь вопросов для clarify

1. Действует ли правка конфига на идущий запуск - варианты: пределы и гейты новые, порядок прежний; все по началу запуска; все новое. Рекомендация - первый, потому что `blocked` из-за неверного гейта чинится без нового запуска.
