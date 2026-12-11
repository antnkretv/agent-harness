# Claude Code: harness

- Зависимости сессии восстанавливает хук `SessionStart` в [`.claude/settings.json`](../.claude/settings.json): `hooks/dispatch.py --fetch session-start claude`.
- Шаг [`simplify`](prompts/steps/simplification/simplify.md) ведет субагент упрощения: промпт готовит и ответ сверяет `--run simplify` конвейера.
- Тексты, которые публикуешь инструментами поставщика кода, проверяет хук [`forge-text-lint.py`](hooks/forge-text-lint.py).
