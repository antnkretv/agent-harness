#!/usr/bin/env bash
# Хук агентов репозитория комплекта: README.md и AGENTS.md в любом каталоге правит только человек.
# start запоминает файлы, измененные до сессии; отказ - только на файлы, измененные после старта.
grep -q '"stop_hook_active": *true' && exit 0
cd "$(dirname "$0")/../.." || exit 0
base="$(git rev-parse --git-dir)/human-files.base"
changed() {
  git -c core.quotePath=false status --porcelain -z --untracked-files=all --no-renames | tr '\0' '\n' | cut -c4- |
    grep -E '(^|/)(README|AGENTS)\.md$' | sort
}
[ "$1" = start ] && { changed > "$base"; exit 0; }
files="$(changed | comm -23 - "$( [ -f "$base" ] && echo "$base" || echo /dev/null)" | tr '\n' ' ')"
[ -n "$files" ] || exit 0
text="$(printf 'README.md и AGENTS.md правит только человек: не меняй %s' "${files% }" | sed 's/\\/\\\\/g; s/"/\\"/g')"
[ "$1" = cursor ] && printf '{"followup_message": "%s"}\n' "$text" || printf '{"decision": "block", "reason": "%s"}\n' "$text"
