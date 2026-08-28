#!/usr/bin/env bash
# Копирует workflow мониторинга в .github/workflows/ и пушит в репозиторий.
# Запускать из клона репозитория, у вас должны быть права на push.
#   bash scripts/install_workflow.sh
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p .github/workflows
cp workflows/monitor.yml .github/workflows/monitor.yml

if ! git diff --quiet -- .github/workflows/monitor.yml 2>/dev/null || [ -n "$(git ls-files --others --exclude-standard .github/workflows/monitor.yml)" ]; then
  git add .github/workflows/monitor.yml
  git commit -m "Добавлен workflow Avito Monitor" || true
fi
git push
echo "Готово! Workflow активирован: вкладка Actions → Avito Monitor."
