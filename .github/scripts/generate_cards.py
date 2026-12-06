"""Generates self-hosted GitHub stats and top-languages SVG cards for profile READMEs.

Implements the exact rank formula from anuraghazra/github-readme-stats so the
rendered grade reflects real commits, PRs, issues, reviews, stars, and followers
without relying on rate-limited public Vercel endpoints.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GH_USER", "YashrajMiyatra")
TOKEN = os.environ["GH_TOKEN"]

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
      totalPullRequestReviewContributions
    }
    pullRequests(first: 1) { totalCount }
    openIssues: issues(states: OPEN) { totalCount }
    closedIssues: issues(states: CLOSED) { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, orderBy: {field: STARGAZERS, direction: DESC}) {
      nodes {
        stargazerCount
        languages(first: 6, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name color }
          }
        }
      }
    }
  }
}
"""


def fetch_graphql(login: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "profile-stats-generator",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode())
    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL error: {data['errors']}")
    return data["data"]["user"]


def exp_cdf(x: float) -> float:
    return 1.0 - (2.0 ** (-x))


def log_normal_cdf(x: float) -> float:
    return x / (1.0 + x)


def calculate_rank(
    commits: int, prs: int, issues: int, reviews: int, stars: int, followers: int
) -> tuple[str, float]:
    thresholds = [1, 12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100]
    levels = ["S", "A+", "A", "A-", "B+", "B", "B-", "C+", "C"]

    weighted = (
        2 * exp_cdf(commits / 250.0)
        + 3 * exp_cdf(prs / 50.0)
        + 1 * exp_cdf(issues / 25.0)
        + 1 * exp_cdf(reviews / 2.0)
        + 4 * log_normal_cdf(stars / 50.0)
        + 1 * log_normal_cdf(followers / 10.0)
    )
    rank = 1.0 - weighted / 12.0
    pct = rank * 100.0
    for threshold, level in zip(thresholds, levels):
        if pct <= threshold:
            return level, pct
    return "C", pct


def render_stats_svg(stats: dict, grade: str, pct: float) -> str:
    grade_color = {
        "S": "#ffd700",
        "A+": "#3fb950",
        "A": "#58a6ff",
        "A-": "#58a6ff",
    }.get(grade, "#d29922")

    # Ring circumference = 2 * pi * 38 = 238.76
    progress = max(0.05, min(1.0, (100.0 - pct) / 100.0))
    dash = 238.76 * progress

    rows = [
        ("Total Stars Earned", f"{stats['stars']:,}"),
        ("Commits (This Year)", f"{stats['commits']:,}"),
        ("Total PRs", f"{stats['prs']:,}"),
        ("Code Reviews", f"{stats['reviews']:,}"),
        ("Total Issues", f"{stats['issues']:,}"),
        ("Followers", f"{stats['followers']:,}"),
    ]

    row_svg = []
    for idx, (label, val) in enumerate(rows):
        y = 74 + idx * 24
        row_svg.append(
            f'<text x="24" y="{y}" class="lbl">{escape(label)}:</text>'
            f'<text x="235" y="{y}" text-anchor="end" class="val">{escape(val)}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="430" height="225" viewBox="0 0 430 225" role="img" aria-label="{escape(USERNAME)} GitHub Stats">
  <style>
    .bg {{ fill: #0d1117; stroke: #30363d; stroke-width: 1.2; }}
    .title {{ font: 700 16px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #58a6ff; }}
    .lbl {{ font: 500 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #c9d1d9; }}
    .val {{ font: 700 13px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; fill: #f0f6fc; }}
    .grade {{ font: 800 24px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: {grade_color}; }}
    .sub {{ font: 500 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #8b949e; }}
  </style>
  <rect x="1" y="1" width="428" height="223" rx="10" class="bg"/>
  <text x="24" y="34" class="title">{escape(USERNAME)}&apos;s GitHub Stats</text>
  {"".join(row_svg)}
  <g transform="translate(340, 122)">
    <circle cx="0" cy="0" r="38" fill="none" stroke="#21262d" stroke-width="6"/>
    <circle cx="0" cy="0" r="38" fill="none" stroke="{grade_color}" stroke-width="6"
            stroke-linecap="round" stroke-dasharray="{dash:.1f} 240" transform="rotate(-90)"/>
    <text x="0" y="7" text-anchor="middle" class="grade">{escape(grade)}</text>
    <text x="0" y="58" text-anchor="middle" class="sub">Top {pct:.1f}%</text>
  </g>
</svg>
"""


def render_langs_svg(langs: list[tuple[str, str, int]]) -> str:
    top = langs[:8]
    shown_total = sum(sz for _, _, sz in top) or 1
    all_total = sum(sz for _, _, sz in langs) or 1

    bar_parts = []
    legend_parts = []
    x_cursor = 24.0
    bar_width = 382.0 - max(0, len(top) - 1) * 1.5

    for i, (name, color, size) in enumerate(top):
        pct = (size / all_total) * 100.0
        w = max(4.0, (size / shown_total) * bar_width)
        bar_parts.append(
            f'<rect x="{x_cursor:.1f}" y="54" width="{w:.1f}" height="10" fill="{escape(color)}" rx="2"/>'
        )
        x_cursor += w + 1.5

        lx = 24 + (i % 2) * 195
        ly = 90 + (i // 2) * 25
        legend_parts.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="5" fill="{escape(color)}"/>'
            f'<text x="{lx + 16}" y="{ly}" class="lbl">{escape(name)} '
            f'<tspan class="sub">{pct:.1f}%</tspan></text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="430" height="225" viewBox="0 0 430 225" role="img" aria-label="Most Used Languages">
  <style>
    .bg {{ fill: #0d1117; stroke: #30363d; stroke-width: 1.2; }}
    .title {{ font: 700 16px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #58a6ff; }}
    .lbl {{ font: 500 13px -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; fill: #c9d1d9; }}
    .sub {{ font: 500 12px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; fill: #8b949e; }}
  </style>
  <rect x="1" y="1" width="428" height="223" rx="10" class="bg"/>
  <text x="24" y="34" class="title">Most Used Languages</text>
  <rect x="24" y="54" width="382" height="10" rx="3" fill="#21262d"/>
  {"".join(bar_parts)}
  {"".join(legend_parts)}
  <text x="406" y="206" text-anchor="end" class="sub">Updated via GitHub Actions</text>
</svg>
"""


def main() -> None:
    user = fetch_graphql(USERNAME)
    contrib = user["contributionsCollection"]
    commits = contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]
    reviews = contrib["totalPullRequestReviewContributions"]
    prs = user["pullRequests"]["totalCount"]
    issues = user["openIssues"]["totalCount"] + user["closedIssues"]["totalCount"]
    followers = user["followers"]["totalCount"]

    stars = 0
    lang_totals: dict[str, tuple[str, int]] = {}
    for repo in user["repositories"]["nodes"]:
        stars += repo["stargazerCount"]
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#8b949e"
            prev_color, prev_size = lang_totals.get(name, (color, 0))
            lang_totals[name] = (prev_color, prev_size + edge["size"])

    grade, pct = calculate_rank(commits, prs, issues, reviews, stars, followers)
    sorted_langs = sorted(
        [(name, color, size) for name, (color, size) in lang_totals.items()],
        key=lambda item: item[2],
        reverse=True,
    )

    assets = Path("assets")
    assets.mkdir(exist_ok=True)
    (assets / "stats-card.svg").write_text(
        render_stats_svg(
            {
                "stars": stars,
                "commits": commits,
                "prs": prs,
                "reviews": reviews,
                "issues": issues,
                "followers": followers,
            },
            grade,
            pct,
        ),
        encoding="utf-8",
    )
    (assets / "langs-card.svg").write_text(render_langs_svg(sorted_langs), encoding="utf-8")


if __name__ == "__main__":
    main()
