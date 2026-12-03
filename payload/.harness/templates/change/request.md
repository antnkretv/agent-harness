## Проблема

<!-- fill -->

## Что сделано

<!-- fill -->

## Что не сделано и почему
<!-- optional -->

<!-- fill -->

## Проверки

<!-- fill -->

## Связанные артефакты (SDD)
<!-- optional -->
<!-- pick: any -->

- **Спека / FR:** <!-- fill -->
- **ADR:** <!-- fill -->
- **План:** <!-- fill -->

## Критерии приемки

| Пункт постановки | Чем закрыт |
| --- | --- |
<!-- fill -->

## Находки
<!-- optional -->

<!-- fill -->

## Тип изменения
<!-- pick: some -->

- [ ] feat - новая функциональность
- [ ] fix - исправление
- [ ] refactor / arch - рефакторинг / изменение арх-зависимостей
- [ ] docs - документация
- [ ] chore / build / ci

## Чеклист
<!-- pick: all -->

- [ ] {{#if setting:agents.findings=same-pr}}Находки по пути починены здесь и перечислены в разделе "Находки"{{else}}Находки разобраны по политике `agents.findings`, дефекты PR починены в нем{{/if}} - `.agents/rules/scope-findings.md`
- [ ] Для каждой сущности определен свой SoT - `.harness/kit/CONTRIBUTING.md` §13, SoT
- [ ] Код соответствует принципам DRY и KISS - `.harness/kit/CONTRIBUTING.md` §13, DRY и KISS <!-- when: feat fix refactor chore -->
- [ ] Новые запросы к данным сверены с запросами модуля - `.harness/kit/prompts/review/criteria/requirements.md` <!-- when: feat fix refactor -->
- [ ] Права и принадлежность данных берутся из серверного контекста - `.harness/kit/CONTRIBUTING.md` §13, безопасность <!-- when: feat fix refactor -->
- [ ] Новые тесты проверяют бизнес-правила, по сценарию на правило - [критерий полезности теста](/.agents/rules/test-usefulness.md) <!-- when: feat fix -->
- [ ] Тексты, ошибки и новые комментарии соответствуют стандартам - [текста](/.agents/rules/text.md) и [комментариев](/.agents/rules/code-comments.md)
- [ ] Документация обновлена у владельца факта - [карта ролей](/.agents/rules/documentation.md#карта-ролей)
- [ ] Документация не пересказывает код, конфигурацию и вывод команд - `.harness/kit/CONTRIBUTING.md` §13, DRY
- [ ] Документы об измененном поведении найдены поиском по репозиторию - `.harness/kit/prompts/steps/verification/finding-audit.md`, п. 1 <!-- when: feat fix docs -->
- [ ] Смена архитектурных границ оформлена правкой действующего ADR или новым ADR - разделы "Жизненный цикл" и "Порог" `.agents/rules/documentation.md#архитектурные-решения` <!-- when: feat refactor -->
