#!/usr/bin/env bash
# Сохраняет state.json в git-ветку `state` (один коммит, force-push).
set -euo pipefail
cd "${GITHUB_WORKSPACE:-$PWD}"

[ -f state.json ] || { echo "state.json не найден — пропускаю"; exit 0; }

# новый state.json сохраняем под другим именем: переключение ветки затрёт рабочий каталог
mv state.json state.new.json

git config user.name  "avito-monitor[bot]"
git config user.email "avito-monitor[bot]@users.noreply.github.com"

if git ls-remote --exit-code --heads origin state >/dev/null 2>&1; then
  git fetch --depth=1 origin state
  git checkout -q -B state FETCH_HEAD
else
  git checkout -q --orphan state
  git rm -q -rf . 2>/dev/null || true
fi

mv state.new.json state.json
git add -f state.json
git commit -q -m "state $(date -u +'%Y-%m-%dT%H:%M:%SZ')" -- state.json || { echo "state: изменений нет"; exit 0; }
git push -f origin state
echo "state: сохранён"
