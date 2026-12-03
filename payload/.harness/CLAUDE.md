# Claude Code: harness

Особенности Claude Code в конвейере harness. `CLAUDE.md` проекта подключает этот файл строкой
`@.harness/kit/CLAUDE.md` вместе с `@AGENTS.md` и `@.harness/kit/AGENTS.md`.

- Зависимости сессии Claude Code восстанавливает хук `SessionStart` в [`.claude/settings.json`](../.claude/settings.json): `hooks/dispatch.py --fetch session-start claude`.
- Шаг [`simplify`](prompts/steps/simplification/simplify.md) запускается командой `/ah-code-simplifier`.
- Тексты, которые Claude Code публикует инструментами поставщика кода, проверяет хук [`forge-text-lint.py`](hooks/forge-text-lint.py).
