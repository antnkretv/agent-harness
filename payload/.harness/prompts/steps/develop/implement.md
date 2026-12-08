# implement

- {{#if setting:agents.findings=same-pr}}Реализуй scope issue, согласованные уточнения и находки по пути (`.agents/rules/ah-scope-findings.md`).{{else}}Реализуй scope issue и согласованные уточнения; с находками по пути поступай по `.agents/rules/ah-scope-findings.md`.{{/if}}
- Следуй корневому [`.harness/kit/AGENTS.md`](../../../AGENTS.md) и применимым skills.
- **Поиск решения:** источник истины и готовое решение для [SoT, DRY и KISS](../../../CONTRIBUTING.md#13-принципы-кода)
  ищи так: символы и ссылки - через LSP, остальное - поиском по дереву, владельца документа - по
  [карте ролей](../../../../.agents/rules/ah-documentation.md#карта-ролей).
- Новые тесты - по [критерию полезности теста](../../../../.agents/rules/ah-test-usefulness.md);
  ноль новых тестов - нормальный результат задачи. Сам пишешь только юнит-тесты; интеграционный,
  архитектурный, e2e и любой другой - только по прямому запросу человека.
- Команды проверок затронутых областей - в профилях `.harness/kit/CONTRIBUTING.md` §6.
- Тема PR и предел размера - по [`.harness/kit/CONTRIBUTING.md` §3](../../../CONTRIBUTING.md#3-pull-requests).

Стейджинг, коммиты и push - по [`.harness/kit/CONTRIBUTING.md` §4](../../../CONTRIBUTING.md#4-коммиты-ии-агентов).
Правки и их упрощение публикуй вместе: новый push отменяет начатый Check.
