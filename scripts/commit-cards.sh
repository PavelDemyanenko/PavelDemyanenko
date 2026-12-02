#!/usr/bin/env bash
set -euo pipefail

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

if [ -z "$(git status --porcelain assets)" ]; then
  echo "cards unchanged"
  exit 0
fi

git add assets
git commit -m "chore: refresh profile cards [skip ci]"
git push
