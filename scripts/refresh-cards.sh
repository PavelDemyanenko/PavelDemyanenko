#!/usr/bin/env bash
# Regenerate the README stat cards with the github-readme-stats renderer.
#
# Why this is a local command and not a workflow: the renderer needs a token
# whose GraphQL reach covers stargazers of other repos. A workflow's ephemeral
# GITHUB_TOKEN is an App installation token and gets
# "Resource not accessible by integration"; putting a personal token in this
# public repo's secrets is the risk we are not taking. So the token is read
# from `gh` at run time and never leaves this machine.
#
# Requires: git, node, npm, curl, gh (authenticated).
set -euo pipefail

# Pinned so the card layout cannot drift under us; bump deliberately.
GRS_SHA="${GRS_SHA:-54a7985aeefda00d5eadb55b80c17c7f976c37d2}"
GH_USER="${GH_USER:-PavelDemyanenko}"
REPOS="${REPOS:-dlp-guardrail mcp-skillguard backlog-mcp-prioritizer figma-mcp-compact gulp-parker chart-pilot}"
PORT="${PORT:-9137}"
# disable_animations: upstream cards fade in via CSS, i.e. their stat rows start
# at opacity:0. That only resolves in renderers that run animations, and these
# files are committed static assets, so the animation is neutralised here.
PARAMS="hide_border=true&theme=transparent&disable_animations=true"

repo_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
out_dir="$repo_root/assets"
work=$(mktemp -d)
server=""
cleanup() {
  [ -n "$server" ] && kill "$server" 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT

git clone --quiet --depth 1 https://github.com/anuraghazra/github-readme-stats.git "$work/grs"
cd "$work/grs"
# --ignore-scripts: the upstream repo's own npm hooks (husky) must not run here.
npm ci --omit=dev --ignore-scripts --no-audit --no-fund >/dev/null
npm install --no-save --ignore-scripts --no-audit --no-fund express@^5.2.1 >/dev/null

PAT_1="$(gh auth token)" PORT="$PORT" CACHE_SECONDS=0 node express.js >"$work/log" 2>&1 &
server=$!

ready=0
for _ in $(seq 1 30); do
  if curl -fsS --noproxy '*' -o /dev/null \
      "http://127.0.0.1:${PORT}/api/pin/?username=${GH_USER}&repo=gulp-parker"; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  cat "$work/log"
  echo "renderer did not become ready on port $PORT" >&2
  exit 1
fi

mkdir -p "$out_dir"
for repo in $REPOS; do
  curl -fsS --noproxy '*' -o "$out_dir/${repo}.svg" \
    "http://127.0.0.1:${PORT}/api/pin/?username=${GH_USER}&repo=${repo}&${PARAMS}"
done
curl -fsS --noproxy '*' -o "$out_dir/stats.svg" \
  "http://127.0.0.1:${PORT}/api?username=${GH_USER}&show_icons=true&${PARAMS}"

# Upstream fades its rows in from opacity:0 via CSS animation. A committed
# static asset must not depend on the viewer running animations (VS Code preview,
# mobile clients and scrapers do not), so the fade is flattened to visible.
python3 - "$out_dir" <<'PY'
import pathlib, re, sys
for path in pathlib.Path(sys.argv[1]).glob("*.svg"):
    text = path.read_text(encoding="utf-8")
    fixed = re.sub(r"(\.stagger\s*\{\s*)opacity:\s*0;", r"\g<1>opacity: 1;", text)
    if fixed != text:
        path.write_text(fixed, encoding="utf-8")
        print("static-safe:", path.name)
PY

if grep -l "Something went wrong" "$out_dir"/*.svg >/dev/null 2>&1; then
  echo "renderer returned an error card:" >&2
  grep -l "Something went wrong" "$out_dir"/*.svg >&2
  exit 1
fi

echo "refreshed $(ls "$out_dir"/*.svg | wc -l) cards in $out_dir"
echo "review with: git -C \"$repo_root\" diff --stat"
