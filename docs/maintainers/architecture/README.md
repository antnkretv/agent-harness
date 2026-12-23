# Архитектура agent-harness 2.0: снимок 19.12.2026

Проект 2.0.0 по задаче [#233](https://github.com/antnkretv/agent-harness/issues/233). База 1.x - ветка `release/1.1.0`, коммит `1ed4419` (`v1.1.0-rc.2`). Решения с альтернативами - в [ADR](../adr/README.md). Форма файлов, контракты и типы - в [`src/`](../../../src/) и пакете [spec/](../spec/README.md): снимок писался раньше них и при расхождении уступает.

| Файл | Что там |
| --- | --- |
| [system.md](system.md) | Части комплекта, движок, приемка, доверие, план реализации |
| [modules.md](modules.md) | Модули, расширения, workflow, структура каталогов |
| [functions-1x.md](functions-1x.md) | Функции 1.1.0 и их место в 2.0 |
| [project-methodology.md](project-methodology.md) | Правила проекта и реестр: исследование на полигоне |

## Диаграммы

| Файл | Что показывает |
| --- | --- |
| [layers-and-modules.drawio](diagrams/layers-and-modules.drawio) | Слои и модули |
| [workflow-issue-dev.drawio](diagrams/workflow-issue-dev.drawio) | Этапы workflow `issue-dev` |
| [ci-trust.drawio](diagrams/ci-trust.drawio) | CI проекта: `ah cicd check` и запуски агента |
| [project-methodology.drawio](diagrams/project-methodology.drawio) | Правила проекта и реестр |

Полигон обезличен: имена проекта, путей, правил, скиллов и ключей задач заменены условными, хеши - заглушками.
