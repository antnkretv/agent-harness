#!/usr/bin/env bash
# Хук агентов репозитория комплекта: README.md и AGENTS.md в любом каталоге правит только человек.
# Отказ, пока такой файл изменен в рабочей копии; Cursor получает его сообщением остановки.
grep -q '"stop_hook_active": *true' && exit 0
cd "$(dirname "$0")/../.." || exit 0
files="$(git status --porcelain --untracked-files=all --no-renames | cut -c4- | grep -E '(^|/)(README|AGENTS)\.md$' | tr '\n' ' ')"
[ -n "$files" ] || exit 0
text="README.md и AGENTS.md правит только человек: откати ${files% }"
[ "$1" = cursor ] && { printf '{"followup_message": "%s"}\n' "$text"; exit 0; }
echo "$text" >&2
exit 2
