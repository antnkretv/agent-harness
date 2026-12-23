# ADR agent-harness 2.0

Решения, на которые опираются разработка и сопровождение 2.0. Новых ADR не заводят: изменившееся или новое решение правят в существующем ADR. История правок - в git.

| ADR | Решение |
| --- | --- |
| [0001](0001-parts-and-boundaries.md) | Части комплекта и границы: ядро, движок, модули |
| [0002](0002-module-contract.md) | Контракт модуля |
| [0003](0003-workflow-format-and-runner.md) | Форматы файлов, workflow из этапов и шагов, исполнитель |
| [0004](0004-acceptance-and-gates.md) | Приемка шага и гейты |
| [0005](0005-iteration-limit-and-blocked.md) | Лимит итераций и `blocked` |
| [0006](0006-human-in-the-loop.md) | Human-in-the-loop: кто начинает запуск и с какими флагами, приемка человеком и пропуск этапов |
| [0007](0007-silent-outside-run.md) | Комплект молчит без запуска |
| [0008](0008-hook-events-and-agent-extension.md) | Общие события хуков и расширение агента |
| [0009](0009-journal-and-events.md) | Журнал и состояние проекта |
| [0010](0010-methodology.md) | Методология - процесс вендора |
| [0011](0011-workflow-customization.md) | Настройка workflow проектом |
| [0012](0012-configuration-layers.md) | Конфиг в три слоя и секреты |
| [0013](0013-install-mode.md) | Режим установки |
| [0015](0015-project-ci.md) | CI проекта: ah cicd check и запуски агента |
| [0016](0016-cross-module-call.md) | Межмодульный вызов через ядро |
| [0017](0017-ci-run-without-journal-transfer.md) | Задание CI - отдельный запуск, замечания исправляет сессия |
| [0018](0018-hooks-without-command-parsing.md) | Хуки без разбора текста команд, коммит делает комплект |
