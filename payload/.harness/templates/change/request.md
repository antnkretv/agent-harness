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

{{harness.changeTypes}}

## Чеклист
<!-- pick: all -->

- [ ] {{#if setting:agents.findings=same-pr}}Находки по пути починены здесь и перечислены в разделе "Находки"{{else}}Находки разобраны по политике `agents.findings`, дефекты PR починены в нем{{/if}} - `.agents/rules/ah-scope-findings.md`
- [ ] Для каждой сущности определен свой SoT - `.harness/kit/CONTRIBUTING.md` §13, SoT
- [ ] Код соответствует принципам DRY и KISS - `.harness/kit/CONTRIBUTING.md` §13, DRY и KISS <!-- when: feat fix refactor arch perf build ci chore -->
- [ ] Новые запросы к данным сверены с запросами модуля - `.harness/kit/prompts/review/requirements.md` <!-- when: feat fix refactor arch perf -->
- [ ] Права и принадлежность данных берутся из серверного контекста - `.harness/kit/CONTRIBUTING.md` §13, безопасность <!-- when: feat fix refactor arch perf -->
- [ ] Новые тесты проверяют бизнес-правила, по сценарию на правило - [критерий полезности теста](/.agents/rules/ah-test-usefulness.md) <!-- when: feat fix test -->
- [ ] Тексты, ошибки и новые комментарии соответствуют стандартам - [текста](/.agents/rules/ah-text.md) и [комментариев](/.agents/rules/ah-code-comments.md)
- [ ] Документация обновлена у владельца факта - [карта ролей](/.agents/rules/ah-documentation.md#карта-ролей)
- [ ] Документация не пересказывает код, конфигурацию и вывод команд - `.harness/kit/CONTRIBUTING.md` §13, DRY
- [ ] Документы об измененном поведении найдены поиском по репозиторию - `.harness/kit/prompts/steps/verification/finding-audit.md`, п. 1 <!-- when: feat fix docs -->
- [ ] Смена архитектурных границ оформлена правкой действующего ADR или новым ADR - разделы "Жизненный цикл" и "Порог" `.agents/rules/ah-documentation.md#архитектурные-решения` <!-- when: feat refactor arch -->
