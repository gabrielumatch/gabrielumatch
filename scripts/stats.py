"""Draws the profile's stats cards, counting private work too.

Needs STATS_TOKEN: a token of the profile's owner with `repo` and `read:user`.
Writes stats/overview.svg and stats/languages.svg. Only totals and language
names leave the API: no repository name is written.
"""

import datetime as dt
import json
import os
import urllib.request
from html import escape
from pathlib import Path

API = "https://api.github.com/graphql"
OUT = Path(__file__).resolve().parent.parent / "stats"
TOKEN = os.environ["STATS_TOKEN"]
# Languages counted as another: the C and BitBake files are C++ projects' code.
ALIASES = {"C": "C++", "BitBake": "C++"}


def query(q: str, **variables) -> dict:
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": q, "variables": variables}).encode(),
        headers={"Authorization": f"Bearer {TOKEN}", "User-Agent": "profile-stats"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.load(resp)
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]


def year_windows(start: dt.datetime, end: dt.datetime):
    """contributionsCollection spans at most a year, so walk it in years."""
    while start < end:
        stop = min(start.replace(year=start.year + 1), end)
        yield start, stop
        start = stop


YEAR = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar { totalContributions }
      totalCommitContributions
      restrictedContributionsCount
      totalPullRequestContributions
      totalPullRequestReviewContributions
      totalIssueContributions
      commitContributionsByRepository(maxRepositories: 100) {
        repository { id }
      }
    }
  }
}"""

REPOS = """
query($after: String) {
  viewer {
    repositories(first: 100, after: $after, ownerAffiliations: OWNER) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes { id isFork isPrivate }
    }
  }
}"""

LANGS = """
query($ids: [ID!]!) {
  nodes(ids: $ids) {
    ... on Repository {
      languages(first: 20, orderBy: {field: SIZE, direction: DESC}) {
        edges { size node { name color } }
      }
    }
  }
}"""


def collect() -> dict:
    viewer = query("{ viewer { login name createdAt } }")["viewer"]
    now = dt.datetime.now(dt.timezone.utc)
    created = dt.datetime.fromisoformat(viewer["createdAt"].replace("Z", "+00:00"))

    totals = dict.fromkeys(
        ["all", "commits", "private", "prs", "reviews", "issues", "last_year"], 0
    )
    touched: set[str] = set()
    for start, stop in year_windows(created, now):
        c = query(YEAR, **{"from": start.isoformat(), "to": stop.isoformat()})[
            "viewer"
        ]["contributionsCollection"]
        totals["all"] += c["contributionCalendar"]["totalContributions"]
        totals["commits"] += c["totalCommitContributions"]
        totals["private"] += c["restrictedContributionsCount"]
        totals["prs"] += c["totalPullRequestContributions"]
        totals["reviews"] += c["totalPullRequestReviewContributions"]
        totals["issues"] += c["totalIssueContributions"]
        touched |= {r["repository"]["id"] for r in c["commitContributionsByRepository"]}
    year_ago = now - dt.timedelta(days=365)
    totals["last_year"] = query(YEAR, **{"from": year_ago.isoformat(), "to": now.isoformat()})[
        "viewer"
    ]["contributionsCollection"]["contributionCalendar"]["totalContributions"]

    owned, private, after = [], 0, None
    while True:
        page = query(REPOS, after=after)["viewer"]["repositories"]
        for r in page["nodes"]:
            private += r["isPrivate"]
            if not r["isFork"]:
                owned.append(r["id"])
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    totals["repos"] = page["totalCount"]
    totals["private_repos"] = private
    totals["contributed_repos"] = len(touched | set(owned))

    sizes: dict[str, int] = {}
    colors: dict[str, str] = {}
    ids = sorted(touched | set(owned))
    for i in range(0, len(ids), 50):
        for repo in query(LANGS, ids=ids[i : i + 50])["nodes"]:
            for edge in (repo or {}).get("languages", {}).get("edges", []):
                name = ALIASES.get(edge["node"]["name"], edge["node"]["name"])
                sizes[name] = sizes.get(name, 0) + edge["size"]
                if name == edge["node"]["name"] or name not in colors:
                    colors[name] = edge["node"]["color"] or "#8b949e"
    return {"viewer": viewer, "totals": totals, "sizes": sizes, "colors": colors}


STYLE = """<style>
  .title { font: 600 18px 'Segoe UI', Ubuntu, Sans-Serif; fill: #fe428e; }
  .label { font: 400 14px 'Segoe UI', Ubuntu, Sans-Serif; fill: #f8d847; }
  .value { font: 700 14px 'Segoe UI', Ubuntu, Sans-Serif; fill: #a9fef7; }
  .note  { font: 400 11px 'Segoe UI', Ubuntu, Sans-Serif; fill: #a9fef7; opacity: .7; }
</style>"""


def card(width: int, height: int, title: str, body: str, note: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">
{STYLE}
<rect x="0.5" y="0.5" rx="6" width="{width - 1}" height="{height - 1}" fill="#141321" stroke="#e4e2e2" stroke-opacity=".2"/>
<text x="25" y="35" class="title">{escape(title)}</text>
{body}
<text x="25" y="{height - 14}" class="note">{escape(note)}</text>
</svg>
"""


def overview(data: dict, updated: str) -> str:
    t = data["totals"]
    rows = [
        ("Contributions (last 12 months)", t["last_year"]),
        ("Contributions (all time)", t["all"]),
        ("Commits", t["commits"]),
        ("Issues", t["issues"]),
        ("Pull requests", t["prs"]),
        ("Code reviews", t["reviews"]),
        ("Repositories (private)", f"{t['repos']} ({t['private_repos']})"),
        ("Repositories contributed to", t["contributed_repos"]),
    ]
    body = "\n".join(
        f'<text x="25" y="{70 + i * 26}" class="label">{escape(k)}</text>'
        f'<text x="400" y="{70 + i * 26}" class="value" text-anchor="end">'
        f"{v:,}</text>"
        if isinstance(v, int)
        else f'<text x="25" y="{70 + i * 26}" class="label">{escape(k)}</text>'
        f'<text x="400" y="{70 + i * 26}" class="value" text-anchor="end">{escape(v)}</text>'
        for i, (k, v) in enumerate(rows)
    )
    name = data["viewer"]["name"] or data["viewer"]["login"]
    return card(425, 70 + len(rows) * 26 + 20, f"{name}'s GitHub Stats", body,
                f"Public and private · updated {updated}")


def languages(data: dict, updated: str, top: int = 8) -> str:
    sizes = data["sizes"]
    total = sum(sizes.values()) or 1
    ranked = sorted(sizes.items(), key=lambda kv: kv[1], reverse=True)[:top]
    bar, x = [], 25.0
    for name, size in ranked:
        w = 300 * size / total
        bar.append(f'<rect x="{x:.2f}" y="52" width="{w:.2f}" height="8" fill="{data["colors"][name]}"/>')
        x += w
    items = []
    for i, (name, size) in enumerate(ranked):
        cx, cy = 25 + (i % 2) * 150, 85 + (i // 2) * 24
        items.append(
            f'<circle cx="{cx + 5}" cy="{cy - 4}" r="5" fill="{data["colors"][name]}"/>'
            f'<text x="{cx + 16}" y="{cy}" class="label">{escape(name)} '
            f'<tspan class="value">{100 * size / total:.1f}%</tspan></text>'
        )
    height = 85 + ((len(ranked) + 1) // 2) * 24 + 16
    body = '<clipPath id="bar"><rect x="25" y="52" width="300" height="8" rx="4"/></clipPath>'
    body += f'<g clip-path="url(#bar)">{"".join(bar)}</g>' + "\n".join(items)
    return card(350, height, "Most Used Languages", body,
                f"Public and private · updated {updated}")


def main() -> None:
    data = collect()
    updated = dt.date.today().isoformat()
    OUT.mkdir(exist_ok=True)
    (OUT / "overview.svg").write_text(overview(data, updated))
    (OUT / "languages.svg").write_text(languages(data, updated))
    print(json.dumps(data["totals"]))


if __name__ == "__main__":
    main()
