#!/usr/bin/env bash
# Архив и сумму кладет в dist/ из индекса git, пакет - в dist/pypi/ из рабочей копии.
set -euo pipefail
cd "$(dirname "$0")/.."

version="$(python3 -c 'import json; print(json.load(open("src/kit.json"))["version"])')"
name="agent-harness-$version"

rm -rf dist
mkdir dist
echo "*" > dist/.gitignore
git archive --mtime="$(git log -1 --format=%cI)" --prefix="$name/" -o "dist/$name.tar.gz" "$(git write-tree):src"
(cd dist && sha256sum "$name.tar.gz" > agent-harness.sha256)
uv build -o dist/pypi
