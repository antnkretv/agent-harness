# Документация {{project.name}}

Справка комплекта harness - [ее индекс]({{harness.docs}}/README.md). Ниже - документы проекта.

<!-- project:begin -->
## Стандарты и правила

| Документ | О чем |
| --- | --- |
| [текст для человека](/.agents/rules/text.md) | документация, сообщения, логи, коммиты, задачи, PR и ответы агента |
| [стандарт документации](/.agents/rules/documentation.md) | где живет какой документ и как он пишется |
| [слой комментариев](/.agents/rules/code-comments.md) | когда комментарий нужен, где и на каком языке он пишется |
| [критерий полезности тестов](/.agents/rules/test-usefulness.md) | какой тест пишется, а какой нет |
| [глоссарий](/.agents/rules/product-terms.md) | одно понятие - один термин во всех текстах проекта |
| [находки по пути](/.agents/rules/scope-findings.md) | попутные находки, дефекты PR и целевая архитектура без legacy-кода |
{{#if module:alert-triage}}| [алерты](/{{docs.paths.operations}}/alerting.md) | правила, маршрутизация и цели надежности проекта |
{{/if}}| [решения (ADR)](/{{docs.paths.adr}}/README.md) | реестр архитектурных решений |
| [фичи](/{{docs.paths.features}}/README.md) | индекс продуктовых фич |

{{#if module:sdd/speckit}}Спеки: реестр - [`specs/README.md`](/specs/README.md), правило - [`.agents/rules/specs.md`](/.agents/rules/specs.md),
конституция SDD - [`.specify/memory/constitution.md`](/.specify/memory/constitution.md).

{{/if}}## Приложения

| Каталог | Стек | Документ | Гейт |
| --- | --- | --- | --- |
{{harness.appRows}}

Стек, команды разработки и карта архитектуры каждого приложения - в его документе.
<!-- project:end -->
