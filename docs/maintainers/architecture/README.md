# Архитектура agent-harness 2.0: снимок 19.12.2026

Проект 2.0.0 по задаче [#233](https://github.com/antnkretv/agent-harness/issues/233). База 1.x - ветка `release/1.1.0`, коммит `1ed4419` (`v1.1.0-rc.2`). Снимок обновляется, пока проект не согласован в #233. После согласования решения записывают в [ADR](../adr/README.md).

| Файл | Что там |
| --- | --- |
| [system.md](system.md) | Части комплекта, движок, приемка, доверие, план реализации |
| [modules.md](modules.md) | Модули, расширения, pipelines, структура каталогов |
| [functions-1x.md](functions-1x.md) | Функции 1.1.0 и их место в 2.0 |
| [project-methodology.md](project-methodology.md) | Правила проекта и реестр: исследование на полигоне |
| [registry-example.md](registry-example.md) | Пример реестра правил и скиллов проекта |

## Диаграммы

| Файл | Что показывает |
| --- | --- |
| [layers-and-modules.drawio](diagrams/layers-and-modules.drawio) | Слои и модули |
| [pipeline-develop.drawio](diagrams/pipeline-develop.drawio) | Pipeline `develop` |
| [ci-trust.drawio](diagrams/ci-trust.drawio) | CI проекта: `ah check` и запуски агента |
| [project-methodology.drawio](diagrams/project-methodology.drawio) | Правила проекта и реестр |

Полигон обезличен: имена проекта, путей, правил, скиллов и ключей задач заменены условными, хеши - заглушками.
