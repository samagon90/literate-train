#!/usr/bin/env bash
# Загружает state.json из git-ветки `state` в рабочую директорию.
set -euo pipefail
cd "${GITHUB_WORKSPACE:-$PWD}"

if [ "${RESET_STATE:-false}" = "true" ]; then
  rm -f state.json
  echo '{}' > state.json
  echo "state: сброшен"
  exit 0
fi

if git ls-remote --exit-code --heads origin state >/dev/null 2>&1; then
  git fetch --depth=1 origin state
  git show FETCH_HEAD:state.json > state.json 2>/dev/null || { echo '{}' > state.json; }
  echo "state: загружен из ветки state"
else
  echo '{}' > state.json
  echo "state: ветки нет — начинаем с чистого состояния"
fi
