#!/usr/bin/env python3
"""Render README stat cards from the GitHub REST API into assets/.

No third-party renderer and no privileged credential: everything shown here is
public REST data, so CI can run on the job's own ephemeral GITHUB_TOKEN (or
without one). Layout follows the familiar repo-card shape: title, description,
then language / stars / forks.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.sax.saxutils as sax

API = "https://api.github.com"

# Octicons (MIT), same glyphs the well-known stats cards use.
ICON_REPO = (
    "M2 2.5A2.5 2.5 0 014.5 0h8.75a.75.75 0 01.75.75v12.5a.75.75 0 01-.75.75h-2.5"
    "a.75.75 0 110-1.5h1.75v-2h-8a1 1 0 00-.714 1.7.75.75 0 01-1.072 1.05A2.495 "
    "2.495 0 012 11.5v-9zm10.5-1V9h-8c-.356 0-.694.074-1 .208V2.5a1 1 0 011-1h8zM5 "
    "12.25v3.25a.25.25 0 00.4.2l1.45-1.087a.25.25 0 01.3 0L8.6 15.7a.25.25 0 "
    "00.4-.2v-3.25a.25.25 0 00-.25-.25h-3.5a.25.25 0 00-.25.25z"
)
ICON_STAR = (
    "M8 .25a.75.75 0 01.673.418l1.882 3.815 4.21.612a.75.75 0 01.416 1.279l-3.046 "
    "2.97.719 4.192a.75.75 0 01-1.088.791L8 12.347l-3.766 1.98a.75.75 0 "
    "01-1.088-.79l.72-4.194L.818 6.374a.75.75 0 01.416-1.28l4.21-.611L7.327.668A.75.75 "
    "0 018 .25zm0 2.445L6.615 5.5a.75.75 0 01-.564.41l-3.097.45 2.24 2.184a.75.75 0 "
    "01.216.664l-.528 3.084 2.769-1.456a.75.75 0 01.698 0l2.77 1.456-.53-3.084a.75.75 0 "
    "01.216-.664l2.24-2.183-3.096-.45a.75.75 0 01-.564-.41L8 2.694v.001z"
)
ICON_FORK = (
    "M5 3.25a.75.75 0 11-1.5 0 .75.75 0 011.5 0zm0 2.122a2.25 2.25 0 10-1.5 0v.878A2.25 "
    "2.25 0 005.75 8.5h1.5v2.128a2.251 2.251 0 101.5 0V8.5h1.5a2.25 2.25 0 002.25-2.25v-.878a2.25 "
    "2.25 0 10-1.5 0v.878a.75.75 0 01-.75.75h-4.5A.75.75 0 015 6.25v-.878zm3.75 "
    "7.378a.75.75 0 11-1.5 0 .75.75 0 011.5 0zm3-8.75a.75.75 0 100-1.5.75.75 0 000 1.5z"
)
ICON_PEOPLE = (
    "M2 5.5a3.5 3.5 0 1 1 5.898 2.549 5.508 5.508 0 0 1 3.034 4.084.75.75 0 1 "
    "1-1.482.235 4 4 0 0 0-7.9 0 .75.75 0 0 1-1.482-.236A5.507 5.507 0 0 1 3.102 "
    "8.05 3.493 3.493 0 0 1 2 5.5ZM11 4a3.001 3.001 0 0 1 2.22 5.018 5.01 5.01 0 0 1 "
    "2.56 3.012.749.749 0 0 1-.885.954.752.752 0 0 1-.549-.514 3.507 3.507 0 0 "
    "0-2.522-2.372.75.75 0 0 1-.574-.73v-.352a.75.75 0 0 1 .416-.672A1.5 1.5 0 0 0 11 "
    "5.5.75.75 0 0 1 11 4Zm-5.5-.5a2 2 0 1 0-.001 3.999A2 2 0 0 0 5.5 3.5Z"
)

PALETTE = {
    # Single palette that stays legible on GitHub's light (#ffffff) and dark
    # (#0d1117) canvas, so one image per card is enough.
    "title": "#388BFD",
    "text": "#6E7781",
    "icon": "#6E7781",
}

# GitHub dropped `color` from /languages, and the REST repo payload has no colour
# either, so the linguist colours for the pinned repos are kept here. Anything
# unknown falls back to the neutral icon grey — decorative only.
LANGUAGE_COLORS = {
    "Java": "#b07219",
    "JavaScript": "#f1e05a",
    "Python": "#3572A5",
    "TypeScript": "#3178c6",
}

# Repo descriptions are plain text in the API, so ":name:" shortcodes arrive
# unrendered. Known ones become emoji, the rest are dropped rather than shown
# as raw markup.
EMOJI = {
    "bar_chart": "📊",
    "chart_with_upwards_trend": "📈",
    "rocket": "🚀",
    "sparkles": "✨",
    "wrench": "🔧",
    "bulb": "💡",
    "fire": "🔥",
    "gear": "⚙️",
    "mag": "🔍",
    "shield": "🛡️",
}


def get(path, token):
    """GET a GitHub REST resource, following pagination out of the caller."""
    req = urllib.request.Request(
        f"{API}{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "profile-cards",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def esc(value):
    return sax.escape(value if value is not None else "")


def short(value):
    """1234 -> 1.2k, matching how the familiar cards format counts."""
    n = int(value)
    if n < 1000:
        return str(n)
    if n < 10000:
        return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + "k"
    return str(n // 1000) + "k"


def wrap(text, limit, lines):
    words, out, cur = text.split(), [], ""
    for word in words:
        candidate = f"{cur} {word}".strip()
        if len(candidate) <= limit:
            cur = candidate
            continue
        if cur:
            out.append(cur)
        cur = word
        if len(out) == lines:
            break
    if len(out) < lines and cur:
        out.append(cur)
    if len(out) > lines:
        out = out[:lines]
    consumed = sum(len(line) + 1 for line in out)
    if consumed < len(text):
        # Cut on a word boundary so the tail reads "…" not a broken word.
        trimmed = out[-1][:limit].rsplit(" ", 1)[0]
        out[-1] = f"{trimmed}…"
    return out


def svg(width, height, body):
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        'fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="stat card">\n'
        f'{body}</svg>\n'
    )


def clean_description(text):
    text = re.sub(r":([a-z0-9_+-]+):", lambda m: EMOJI.get(m.group(1), ""), text)
    return re.sub(r"\s{2,}", " ", text).strip()


def pin_card(repo, out_dir):
    name = repo["name"]
    description = clean_description(repo.get("description") or "")
    lines = wrap(description, 48, 2) if description else []

    desc_top, desc_step = 70, 17
    last_desc = desc_top + (len(lines) - 1) * desc_step if lines else 52
    meta_y = last_desc + 24
    height = meta_y + 18

    rows = []
    left = 25
    if repo.get("language"):
        dot = LANGUAGE_COLORS.get(repo["language"], PALETTE["icon"])
        rows.append(
            f'<circle cx="{left + 5}" cy="{meta_y - 4}" r="5" fill="{dot}"/>'
            f'<text x="{left + 16}" y="{meta_y}" font-family="Segoe UI, Ubuntu, Sans-Serif" '
            f'font-size="12" fill="{PALETTE["text"]}">{esc(repo["language"])}</text>'
        )
        left += 145
    for icon, value in ((ICON_STAR, repo["stargazers_count"]), (ICON_FORK, repo["forks_count"])):
        rows.append(
            f'<g transform="translate({left} {meta_y - 14}) scale(0.85)">'
            f'<path fill-rule="evenodd" fill="{PALETTE["icon"]}" d="{icon}"/></g>'
            f'<text x="{left + 20}" y="{meta_y}" font-family="Segoe UI, Ubuntu, Sans-Serif" '
            f'font-size="12" fill="{PALETTE["text"]}">{short(value)}</text>'
        )
        left += 120

    body = (
        f'<rect x="0.5" y="0.5" width="{400 - 1}" height="{height - 1}" rx="4.5" '
        f'fill="none" stroke="{PALETTE["text"]}" stroke-opacity="0.35"/>\n'
        f'<g transform="translate(25 27) scale(0.95)"><path fill-rule="evenodd" '
        f'fill="{PALETTE["title"]}" d="{ICON_REPO}"/></g>\n'
        f'<text x="50" y="45" font-family="Segoe UI, Ubuntu, Sans-Serif" font-size="18" '
        f'font-weight="600" fill="{PALETTE["title"]}">{esc(name)}</text>\n'
    )
    for index, line in enumerate(lines):
        body += (
            f'<text x="25" y="{desc_top + index * desc_step}" font-family="Segoe UI, Ubuntu, Sans-Serif" '
            f'font-size="13" fill="{PALETTE["text"]}">{esc(line)}</text>\n'
        )
    body += "".join(rows) + "\n"
    write(out_dir, f"{repo['name']}.svg", svg(400, height, body))


def stats_card(user, repos, out_dir, title):
    stars = sum(r["stargazers_count"] for r in repos)
    forks = sum(r["forks_count"] for r in repos)
    rows = [
        (ICON_STAR, "Stars earned", short(stars)),
        (ICON_REPO, "Public repositories", short(user["public_repos"])),
        (ICON_FORK, "Forks given", short(forks)),
        (ICON_PEOPLE, "Followers", short(user["followers"])),
    ]
    height = 60 + 34 * len(rows)
    body = (
        f'<rect x="0.5" y="0.5" width="{400 - 1}" height="{height - 1}" rx="4.5" '
        f'fill="none" stroke="{PALETTE["text"]}" stroke-opacity="0.35"/>\n'
        f'<text x="25" y="42" font-family="Segoe UI, Ubuntu, Sans-Serif" font-size="18" '
        f'font-weight="600" fill="{PALETTE["title"]}">{esc(title)}</text>\n'
    )
    for index, (icon, label, value) in enumerate(rows):
        y = 72 + index * 34
        body += (
            f'<g transform="translate(25 {y - 13}) scale(0.8)"><path fill-rule="evenodd" '
            f'fill="{PALETTE["icon"]}" d="{icon}"/></g>'
            f'<text x="50" y="{y}" font-family="Segoe UI, Ubuntu, Sans-Serif" font-size="14" '
            f'fill="{PALETTE["text"]}">{esc(label)}</text>'
            f'<text x="375" y="{y}" text-anchor="end" font-family="Segoe UI, Ubuntu, Sans-Serif" '
            f'font-size="14" font-weight="600" fill="{PALETTE["title"]}">{esc(value)}</text>\n'
        )
    write(out_dir, "stats.svg", svg(400, height, body))


def write(out_dir, filename, content):
    path = os.path.join(out_dir, filename)
    previous = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    if previous == content:
        print(f"unchanged {filename}")
        return
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    print(f"wrote {filename}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default=os.environ.get("GH_USER", "PavelDemyanenko"))
    parser.add_argument("--repos", default=os.environ.get("REPOS", ""))
    parser.add_argument("--title", default=os.environ.get("STATS_TITLE", ""))
    parser.add_argument("--out", default="assets")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or ""
    os.makedirs(args.out, exist_ok=True)
    failed = []

    for name in args.repos.split():
        try:
            pin_card(get(f"/repos/{args.user}/{name}", token), args.out)
        except urllib.error.HTTPError as error:
            # One renamed or privatized repo must not freeze every other card:
            # its previous SVG stays, and the non-zero exit makes it visible.
            print(f"warning: {name}: HTTP {error.code}, keeping existing card", file=sys.stderr)
            failed.append(name)

    try:
        all_repos, page = [], 1
        while True:
            chunk = get(f"/users/{args.user}/repos?per_page=100&page={page}", token)
            all_repos += chunk
            if len(chunk) < 100:
                break
            page += 1
        user = get(f"/users/{args.user}", token)
        stats_card(user, all_repos, args.out, args.title or f"{args.user}'s GitHub Stats")
    except urllib.error.HTTPError as error:
        print(f"warning: stats: HTTP {error.code}, keeping existing card", file=sys.stderr)
        failed.append("stats")

    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.URLError as error:
        # Network/API failure: cards on main keep their last good content.
        code = getattr(error, "code", "network")
        print(f"GitHub API error {code}: {error.reason}", file=sys.stderr)
        sys.exit(1)
