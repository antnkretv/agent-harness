# Claude Code: harness

- Зависимости сессии восстанавливает хук `SessionStart` в [`.claude/settings.json`](../.claude/settings.json): `hooks/dispatch.py --fetch session-start claude`.
{{#if module:rule/simplify}}- Шаг [`simplify`](prompts/steps/simplification/simplify.md) запускай командой `/ah-code-simplifier`.
{{/if}}- Тексты, которые публикуешь инструментами поставщика кода, проверяет хук [`forge-text-lint.py`](hooks/forge-text-lint.py).
