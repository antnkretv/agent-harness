# Документация {{project.name}}

Документы методологии harness - конвейеры, SDD, шаблоны, промпты, окружение и параметры - перечисляет
`{{harness.docs}}/README.md`. Ниже - документы проекта.

<!-- project:begin -->
## Стандарты и правила

| Документ | О чем |
| --- | --- |
| [текст для человека](../.agents/rules/text.md) | сообщения, ошибки, PR, логи и правила письма для всех стеков |
| [стандарт документации](../.agents/rules/documentation.md) | где живет какой документ и как он пишется |
| [слой комментариев](../.agents/rules/code-comments.md) | когда комментарий нужен и как его проверяет гейт |
| [критерий полезности тестов](../.agents/rules/test-usefulness.md) | какой тест пишется, а какой нет |
| [глоссарий](../.agents/rules/product-terms.md) | одно понятие - один термин во всех текстах проекта |
{{#if module:alert-triage}}| [алерты](platform/operations/alerting.md) | правила, маршрутизация и цели надежности проекта |
{{/if}}| [решения (ADR)](platform/adr/README.md) | реестр архитектурных решений |
| [фичи](features/README.md) | индекс продуктовых фич |

{{#if module:sdd/speckit}}Реестр спек - [`specs/README.md`](../specs/README.md), конституция SDD -
[`.specify/memory/constitution.md`](../.specify/memory/constitution.md).

{{/if}}## Приложения

| Каталог | Стек | Документ | Гейт |
| --- | --- | --- | --- |
{{harness.appRows}}

Стек, команды разработки и карта архитектуры каждого приложения - в его документе.
<!-- project:end -->
