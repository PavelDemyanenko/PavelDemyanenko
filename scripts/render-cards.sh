#!/usr/bin/env bash
# Renders github-readme-stats cards against the locally started renderer (see
# .github/workflows/stats.yml) into assets/. Exits non-zero on any error card.
set -euo pipefail

: "${GH_USER:?username required}"
: "${REPOS:?repo list required}"
: "${PORT:=9123}"

node .grs/express.js > grs.log 2>&1 &
server=$!
trap 'kill "$server" 2>/dev/null || true' EXIT

first_repo=$(echo "$REPOS" | cut -d' ' -f1)
ready=0
for _ in $(seq 1 30); do
  if curl -fsS --noproxy '*' "http://127.0.0.1:${PORT}/api/pin/?username=${GH_USER}&repo=${first_repo}" -o /dev/null; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  cat grs.log
  echo "renderer did not become ready"
  exit 1
fi

# card_width is ignored by /api/pin (fixed 400px), so cards keep native sizes.
base="bg_color=00000000&border_color=00000000&hide_border=true&disable_animations=true"
title_light="0969DA"; text_light="57606A"; icon_light="6E7781"
title_dark="58A6FF";  text_dark="8B949E";  icon_dark="D29922"

fetch() {
  local out="$1" path="$2" mode="$3"
  local title text icon
  eval "title=\${title_${mode}}; text=\${text_${mode}}; icon=\${icon_${mode}}"
  curl -fsS --noproxy '*' "http://127.0.0.1:${PORT}/api/${path}&title_color=${title}&text_color=${text}&icon_color=${icon}" \
    -o "assets/${out}"
}

for repo in ${REPOS}; do
  for mode in light dark; do
    fetch "${repo}-${mode}.svg" "pin/?username=${GH_USER}&repo=${repo}&${base}" "${mode}"
  done
done

for mode in light dark; do
  fetch "stats-${mode}.svg" "?username=${GH_USER}&show_icons=true&rank_icon=github&${base}" "${mode}"
done

if grep -lq "Something went wrong" assets/*.svg; then
  echo "error cards rendered:"
  grep -l "Something went wrong" assets/*.svg
  echo "--- error message from first failing card:"
  grep -o '<tspan[^>]*>[^<]*</tspan>' "$(grep -l "Something went wrong" assets/*.svg | head -1)" | sed 's/<[^>]*>//g'
  echo "--- renderer log:"
  tail -20 grs.log
  exit 1
fi

echo "rendered $(ls assets/*.svg | wc -l) cards"
