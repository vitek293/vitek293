#!/usr/bin/env bash
# Одноразовая установка CI-сборки APK.
#
# GitHub выполняет только файлы из .github/workflows/, поэтому один раз положить
# их туда нужно вручную (или этим скриптом). Дальше всё автоматически:
# каждый push в main/arena/** собирает APK, а из main ещё и обновляет Release
# `build-latest` — оттуда APK скачивается на телефон одной ссылкой.
#
# Использование (из корня репозитория):
#   ./scripts/enable-ci.sh
#   git add .github/workflows && git commit -m "ci: build APK" && git push
#
# Первый запуск без локального git: приложите ci/github-actions-build.one-time.yml
# через веб-интерфейс GitHub → Actions, тогда APK появится в Release сразу после
# сборки ветки.

set -euo pipefail

cd "$(dirname "$0")/.."

mkdir -p .github/workflows
cp ci/github-actions-build.yml .github/workflows/build.yml

echo "Готово: .github/workflows/build.yml"
echo
echo "Дальше:"
echo "  git add .github/workflows/build.yml"
echo '  git commit -m "ci: build APK"'
echo "  git push"
echo
echo "После сборки APK будут здесь:"
echo "  https://github.com/vitek293/vitek293/releases/tag/build-latest"
