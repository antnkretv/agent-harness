# Правила агентов harness

Правила комплекта для всех ИИ-агентов репозитория; `AGENTS.md` проекта добавляет правила проекта.

## Перед работой

| Тема | Где |
| --- | --- |
| Документация проекта | [`{{docs.paths.index}}`](../{{docs.paths.index}}) |
| Справка harness | [`README.md`]({{harness.docs}}/README.md) |
| Конвейер | [`ah-issue-dev/pipeline.md`](../.agents/skills/ah-issue-dev/pipeline.md) |
| Git, ветки, коммиты и PR | [`.harness/kit/CONTRIBUTING.md`](CONTRIBUTING.md) и корневой `CONTRIBUTING.md`, если есть |
| Ревью | [общая планка проходов `.harness/kit/prompts/review/common.md`](prompts/review/common.md#вес) и корневой `REVIEW.md`, если есть |
| Skills | `.agents/skills/ah-*` и скиллы проекта в `.agents/skills/`; `SKILL.md` задачи читай целиком |
{{#if module:sdd/speckit}}| SDD | [`ah-specs.md`](../.agents/rules/ah-specs.md), треки - [`specs/README.md`](../specs/README.md) |
{{/if}}
Ревью PR, упрощение и Ready - только шагами [`ah-issue-dev`](../.agents/skills/ah-issue-dev/SKILL.md).

## Области

| Путь | Документация | Skill | Проверка |
| --- | --- | --- | --- |
{{harness.areasTable}}

Команды и версии - в манифестах стека, [`.harness/project/manifest.json`](project/manifest.json) и CI.

## Обязательные правила

- Локальные `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `REVIEW.md`, rules и skills в приложениях не создавай.
- Тексты для людей пиши по [стандарту текста](../.agents/rules/ah-text.md#задачи-изменения-и-ответы-агента): читатель не видел сессию.
- Стейджи только явные пути, без `git add -A` и `git add .` ([§4](CONTRIBUTING.md#4-коммиты-ии-агентов)).
- Ноль комментариев и ноль новых тестов - нормальный результат: [`ah-code-comments.md`](../.agents/rules/ah-code-comments.md), [`ah-test-usefulness.md`](../.agents/rules/ah-test-usefulness.md).
- Без legacy: сразу целевая архитектура, все потребители переведены и проверены с публичным контрактом ([`ah-scope-findings.md`](../.agents/rules/ah-scope-findings.md#целевая-архитектура)), границы держат [гейты стека]({{harness.docs}}/gates.md).
- Требования трассируй в spec, task, issue, commit и PR; метки `FR-NNN` и `NFR-NNN` в код не пиши ([§7](../.agents/rules/ah-code-comments.md#7-что-не-пишут-в-комментарии)).
- Перед расследованием CI, инцидента или производительности обнови базовую ветку и PR.
- Событие PR веди по разделу [`pr-event`](../.agents/skills/ah-issue-dev/SKILL.md#pr-event) `ah-issue-dev`.
- Субагенты пишут код только по прямому поручению человека, в непересекающихся областях, по [шаблону](../.agents/skills/ah-issue-dev/delegated-task.md); координатор проверяет ветку целиком. Без поручения - только разведка.
- Навигация по коду - через LSP, если он подключен.
- {{#if setting:agents.pushback=full}}Проверяй каждое утверждение постановщика: называй пробелы в архитектуре, требованиях, производительности и сложности (KISS) и предлагай лучшее решение.{{/if}}{{#if setting:agents.pushback=critical}}Оспаривай постановку только в критичном: отклонение от архитектуры, требований или логики.{{/if}}{{#unless setting:agents.pushback=none}} Уточнение запрашивай один раз: выбор человека закрывает вопрос.{{else}}Не спорь с постановкой: делай, как сказал человек.{{/unless}}
- Правило снимается правкой правила, а не доводом в задаче; намеренное расхождение называй в PR.
- Правило проекта в своей области важнее правила комплекта; правило, которое проверяет включенный гейт, меняется только правкой правила проекта или записью `rules.<id>.off`.
- {{#if setting:agents.findings=same-pr}}Попутную находку чини в текущем PR, если человек не попросил отложить{{else}}Попутная находка идет по политике `agents.findings`; дефект самого PR и принятый совет ревью чини в нем{{/if}}: [`ah-scope-findings.md`](../.agents/rules/ah-scope-findings.md).
