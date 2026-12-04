# Правила агентов harness

Правила комплекта для всех ИИ-агентов репозитория; `AGENTS.md` проекта добавляет правила проекта.

## Перед работой

| Тема | Где |
| --- | --- |
| Документация проекта | [`docs/README.md`](../docs/README.md) |
| Справка harness | [`README.md`]({{harness.docs}}/README.md) |
| Конвейер | [`.harness/kit/README.md`](README.md) |
| Git, ветки, коммиты и PR | [`.harness/kit/CONTRIBUTING.md`](CONTRIBUTING.md) |
| Ревью | [`.harness/kit/REVIEW.md`](REVIEW.md) |
| Правила проекта сверх комплекта | корневые `CONTRIBUTING.md` и `REVIEW.md`, если команда их ведет |
| Skills | скиллы комплекта `.agents/skills/ah-*` и [`.agents/skills/README.md`](../.agents/skills/README.md) проекта |
{{#if module:sdd/speckit}}| SDD | [`specs.md`](../.agents/rules/specs.md), треки - [`specs/README.md`](../specs/README.md) |
{{/if}}
- `SKILL.md` релевантной задачи читай целиком.
- Ревью PR, упрощение и Ready выполняй только шагами [`ah-issue-dev`](../.agents/skills/ah-issue-dev/SKILL.md).

## Области

| Путь | Документация | Skill | Проверка |
| --- | --- | --- | --- |
{{harness.areasTable}}

Команды и версии определяют манифесты стека, [`.harness/project/manifest.json`](project/manifest.json) и CI.

## Обязательные правила

- Локальные `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `REVIEW.md`, rules и skills внутри приложений не создавай.
- Issue, PR, коммиты, комментарии, ревью и ответы агента пиши для человека без истории сессии - по
  [стандарту текста](../.agents/rules/text.md#задачи-изменения-и-ответы-агента).
- Стейджи только явные пути: без `git add -A`, `git add .` и посторонних изменений ([§4](CONTRIBUTING.md#4-коммиты-ии-агентов)).
- Ноль комментариев и ноль новых тестов - нормальный результат: [`code-comments.md`](../.agents/rules/code-comments.md), [`test-usefulness.md`](../.agents/rules/test-usefulness.md).
- Legacy-код не оставляй: сразу целевая архитектура, все потребители переведены ([`scope-findings.md`](../.agents/rules/scope-findings.md#целевая-архитектура));
  публичный контракт проверяй с ними, границы держат [гейты стека]({{harness.docs}}/gates.md).
- Требования трассируй в spec, task, issue, commit и PR. Метки `FR-NNN` и `NFR-NNN` в комментарии кода не пиши: [`code-comments.md` §7](../.agents/rules/code-comments.md#7-что-не-пишут-в-комментарии).
- Перед расследованием CI, инцидента или производительности обнови сведения о базовой ветке и PR.
- Работу из события PR веди только по разделу [`pr-event`](../.agents/skills/ah-issue-dev/SKILL.md#pr-event) `ah-issue-dev`.
- Субагенты реализуют непересекающиеся области только по прямому поручению человека: координатор пишет постановку
  по [шаблону](../.agents/skills/ah-issue-dev/delegated-task.md) и проверяет ветку целиком. Без поручения веер - только разведка.
- Навигация по коду - через LSP, если он подключен.
- {{#if setting:agents.pushback=full}}Проверяй каждое утверждение постановщика, а не принимай на веру: называй пробелы и спорные места в архитектуре, требованиях, производительности и сложности кода (KISS) и предлагай лучшее решение.{{/if}}{{#if setting:agents.pushback=critical}}Оспаривай постановку только в критичных местах: отклонение от архитектуры, требований или логики.{{/if}}{{#unless setting:agents.pushback=none}} Уточнение запрашивай один раз: выбор человека закрывает вопрос.{{else}}Не спорь с постановкой: делай, как сказал человек.{{/unless}}
- Правило репозитория снимается правкой правила, а не доводом в задаче; намеренное расхождение называй в PR.
- {{#if setting:agents.findings=same-pr}}Попутную находку чини в текущем PR, даже не по теме задачи, если человек не попросил ее отложить; описание правку не заменяет{{else}}Попутная находка вне постановки идет по политике `agents.findings`; дефект самого PR и принятый совет ревью чини в нем{{/if}}: [`scope-findings.md`](../.agents/rules/scope-findings.md).
