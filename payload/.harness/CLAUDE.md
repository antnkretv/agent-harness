# Claude Code: harness

- Зависимости сессии восстанавливает хук `SessionStart` в [`.claude/settings.json`](../.claude/settings.json): `hooks/agent.cmd --fetch session-start claude`.
- Тексты, которые публикуешь инструментами поставщика кода, проверяет хук [`forge-text-lint.py`](hooks/forge-text-lint.py).
