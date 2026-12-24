# Claude Code: harness

- Зависимости сессии восстанавливает хук `SessionStart` в [`.claude/settings.json`](../.claude/settings.json): `hooks/agent.cmd --fetch session-start claude`.
- Тексты, которые публикуешь инструментами поставщика кода, проверяет хук [`forge-text-lint.py`](hooks/forge-text-lint.py).
- Раздел файла комплекта читай инструментом Read или `sed -n '<с>,<по>p'` по номерам строк: `sed` с регулярным выражением
  Claude Code считает правкой и отклоняет вместе со всей командой.
