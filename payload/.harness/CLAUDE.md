# Claude Code: harness

- Зависимости сессии восстанавливает хук `SessionStart` в [`.claude/settings.json`](../.claude/settings.json): `hooks/dispatch.py --fetch session-start claude`.
- Стадию `simplify` skill [`ah-issue-dev`](../.agents/skills/ah-issue-dev/SKILL.md) запускай командой `/ah-code-simplifier`.
- Тексты, которые публикуешь инструментами поставщика кода, проверяет хук [`forge-text-lint.py`](hooks/forge-text-lint.py).
