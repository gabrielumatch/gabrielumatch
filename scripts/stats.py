"""Draws the profile's stats cards, counting private work too.

Needs STATS_TOKEN: a token of the profile's owner with `repo` and `read:user`.
Writes the cards in stats/ and the numbers between the stats markers in
README.md, as text so they can be searched and read without the images. Only
totals and language names leave the API: no repository name is written.

With `user` scope it also keeps the profile bio's contribution count current;
without it, the bio is left alone.
"""

import datetime as dt
import json
import os
import re
import urllib.error
import urllib.request
from html import escape
from pathlib import Path

API = "https://api.github.com/graphql"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "stats"
README = ROOT / "README.md"
TOKEN = os.environ["STATS_TOKEN"]
BIO = "Staff Engineer · AI products, backend and mobile · TypeScript, Python, Rust · {k}k+ contributions in the last year"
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
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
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
    days: dict[str, int] = {}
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
        for week in c["contributionCalendar"]["weeks"]:
            for day in week["contributionDays"]:
                days[day["date"]] = day["contributionCount"]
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
    return {
        "viewer": viewer,
        "totals": totals,
        "sizes": sizes,
        "colors": colors,
        "days": days,
    }


# Theme: the "radical" colors the profile used before.
BG, BORDER = "#141321", "#2a2840"
INK, MUTED, FAINT = "#f5f5f7", "#a9a6c4", "#5d5a7a"
ACCENT, ACCENT_2 = "#fe428e", "#ff8fbb"
FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, Ubuntu, Helvetica, Arial, sans-serif"
HALF_W, HALF_H, FULL_W = 410, 230, 830


def card(width: int, height: int, label: str, body: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)}">
<style>
  text {{ font-family: {FONT}; }}
  .title {{ font-size: 15px; font-weight: 600; fill: {ACCENT}; letter-spacing: .3px; }}
  .label {{ font-size: 13px; fill: {MUTED}; }}
  .value {{ font-size: 13px; font-weight: 700; fill: {INK}; }}
  .big   {{ font-size: 22px; font-weight: 700; fill: {INK}; }}
  .hero  {{ font-size: 52px; font-weight: 800; fill: {INK}; }}
  .small {{ font-size: 11px; fill: {MUTED}; }}
  .note  {{ font-size: 10px; fill: {FAINT}; }}
</style>
<defs>
  <linearGradient id="accent" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{ACCENT_2}"/><stop offset="1" stop-color="{ACCENT}"/>
  </linearGradient>
</defs>
<rect x="0.5" y="0.5" rx="10" width="{width - 1}" height="{height - 1}" fill="{BG}" stroke="{BORDER}"/>
{body}
</svg>
"""


def fmt(n: int) -> str:
    return f"{n:,}"


def overview(data: dict, updated: str) -> str:
    t = data["totals"]
    tiles = [
        ("Contributions", fmt(t["all"])),
        ("Commits", fmt(t["commits"])),
        ("Pull requests", fmt(t["prs"])),
        ("Code reviews", fmt(t["reviews"])),
        ("Repositories", f"{t['repos']}"),
        ("Contributed to", f"{t['contributed_repos']}"),
    ]
    body = ['<text x="24" y="36" class="title">All-time stats</text>']
    for i, (label, value) in enumerate(tiles):
        x, y = 24 + (i % 3) * 124, 62 + (i // 3) * 68
        body.append(
            f'<rect x="{x}" y="{y}" width="114" height="58" rx="8" fill="#1d1b2e"/>'
            f'<text x="{x + 12}" y="{y + 27}" class="big">{value}</text>'
            f'<text x="{x + 12}" y="{y + 45}" class="small">{escape(label)}</text>'
        )
    body.append(
        f'<text x="24" y="{HALF_H - 18}" class="note">Public and private · '
        f"{t['private_repos']} private repositories · updated {updated}</text>"
    )
    return card(HALF_W, HALF_H, "All-time GitHub stats", "\n".join(body))


def languages(data: dict, updated: str, top: int = 6) -> str:
    sizes = data["sizes"]
    total = sum(sizes.values()) or 1
    ranked = sorted(sizes.items(), key=lambda kv: kv[1], reverse=True)[:top]
    body = ['<text x="24" y="36" class="title">Most used languages</text>']
    track_x, track_w = 128, 200
    for i, (name, size) in enumerate(ranked):
        y = 66 + i * 23
        share = size / total
        w = max(4, track_w * share / (ranked[0][1] / total))
        body.append(
            f'<text x="24" y="{y + 4}" class="label">{escape(name)}</text>'
            f'<rect x="{track_x}" y="{y - 5}" width="{track_w}" height="10" rx="5" fill="#1d1b2e"/>'
            f'<rect x="{track_x}" y="{y - 5}" width="{w:.1f}" height="10" rx="5" fill="{data["colors"][name]}"/>'
            f'<text x="{HALF_W - 24}" y="{y + 4}" class="value" text-anchor="end">{100 * share:.1f}%</text>'
        )
    body.append(
        f'<text x="24" y="{HALF_H - 18}" class="note">Share of code in repositories I own or commit to · '
        f"updated {updated}</text>"
    )
    return card(HALF_W, HALF_H, "Most used languages", "\n".join(body))


def streaks(days: dict[str, int], today: dt.date) -> tuple[int, int]:
    longest = run = 0
    for date in sorted(days):
        run = run + 1 if days[date] else 0
        longest = max(longest, run)
    current, day = 0, today
    if not days.get(day.isoformat()):
        day -= dt.timedelta(days=1)  # today may not have started yet
    while days.get(day.isoformat()):
        current += 1
        day -= dt.timedelta(days=1)
    return longest, current


def contributions(data: dict, updated: str) -> str:
    days = data["days"]
    today = dt.date.today()
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    months.reverse()
    counts = [
        sum(c for d, c in days.items() if d.startswith(f"{y:04d}-{m:02d}"))
        for y, m in months
    ]
    total = sum(counts)
    first = dt.date(*months[0], 1).isoformat()
    window = {d: c for d, c in days.items() if d >= first}
    best_day, best_count = max(window.items(), key=lambda kv: kv[1])
    longest, current = streaks(days, today)
    active = sum(1 for c in window.values() if c)

    body = [
        '<text x="28" y="40" class="title">Contributions in the last 12 months</text>',
        f'<text x="26" y="100" class="hero">{fmt(total)}</text>',
        f'<text x="28" y="124" class="label">about {round(total / max(active, 1))} a day on the {active} days I contributed</text>',
    ]
    facts = [
        ("Best day", fmt(best_count), dt.date.fromisoformat(best_day).strftime("%b %-d, %Y")),
        ("Longest streak", f"{longest} days", "in a row"),
        ("Current streak", f"{current} days", "and counting"),
    ]
    for i, (label, value, sub) in enumerate(facts):
        x = 430 + i * 130
        body.append(
            f'<text x="{x}" y="62" class="small">{label}</text>'
            f'<text x="{x}" y="90" class="big">{value}</text>'
            f'<text x="{x}" y="108" class="small">{sub}</text>'
        )

    # Monthly bars: one series, one hue; only the peak is labeled.
    left, right, base, top = 28, FULL_W - 28, 268, 158
    slot = (right - left) / 12
    bar_w = slot - 14
    peak = max(counts) or 1
    body.append(f'<line x1="{left}" x2="{right}" y1="{base}" y2="{base}" stroke="{FAINT}" stroke-width="1"/>')
    for i, ((y, m), c) in enumerate(zip(months, counts)):
        h = max(2, (base - top) * c / peak)
        x = left + i * slot + 7
        r = min(4, bar_w / 2, h / 2)
        # Rounded top, square base.
        body.append(
            f'<path d="M{x:.1f},{base} V{base - h + r:.1f} Q{x:.1f},{base - h:.1f} {x + r:.1f},{base - h:.1f} '
            f'H{x + bar_w - r:.1f} Q{x + bar_w:.1f},{base - h:.1f} {x + bar_w:.1f},{base - h + r:.1f} V{base} Z" '
            f'fill="url(#accent)"><title>{dt.date(y, m, 1).strftime("%b %Y")}: {fmt(c)}</title></path>'
        )
        body.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{base + 17}" class="small" text-anchor="middle">'
            f'{dt.date(y, m, 1).strftime("%b")}</text>'
        )
        if c == peak:
            body.append(
                f'<text x="{x + bar_w / 2:.1f}" y="{base - h - 7:.1f}" class="value" text-anchor="middle">{fmt(c)}</text>'
            )
    body.append(
        f'<text x="28" y="{310}" class="note">Contributions per month, public and private · '
        f'{dt.date(*months[-1], 1).strftime("%b")} is month to date · updated {updated}</text>'
    )
    return card(FULL_W, 326, f"{fmt(total)} contributions in the last 12 months", "\n".join(body))


def last_12_months(days: dict[str, int], today: dt.date) -> dict[str, int]:
    y, m = today.year, today.month
    for _ in range(11):
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    first = dt.date(y, m, 1).isoformat()
    return {d: c for d, c in days.items() if first <= d <= today.isoformat()}


def top_languages(sizes: dict[str, int], n: int = 3) -> str:
    names = [k for k, _ in sorted(sizes.items(), key=lambda kv: kv[1], reverse=True)[:n]]
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else "".join(names)


def highlights(data: dict) -> str:
    """The README's numbers, in HTML text rather than an image."""
    t, today = data["totals"], dt.date.today()
    window = last_12_months(data["days"], today)
    total = sum(window.values())
    active = sum(1 for c in window.values() if c)
    longest, _ = streaks(data["days"], today)
    b = lambda v: f"<b>{v}</b>"
    lines = [
        f"🔥 {b(fmt(total))} contributions in the last 12 months, on {b(active)} different days",
        f"📦 {b(fmt(t['all']))} contributions all-time · {b(t['repos'])} repositories of my own "
        f"({t['private_repos']} private) · {b(t['contributed_repos'])} contributed to",
        f"💻 Mostly {b(top_languages(data['sizes']))} · longest streak {b(f'{longest} days')}",
        f"<sub>Public and private work, updated {today.isoformat()}</sub>",
    ]
    return '<p align="center">\n  ' + "<br/>\n  ".join(lines) + "\n</p>"


def write_readme(block: str) -> None:
    text = README.read_text()
    new, found = re.subn(
        r"<!-- stats:start -->.*?<!-- stats:end -->",
        lambda _: f"<!-- stats:start -->\n{block}\n<!-- stats:end -->",
        text,
        flags=re.S,
    )
    if not found:
        raise RuntimeError("README.md has no stats markers")
    README.write_text(new)


def update_bio(data: dict) -> None:
    window = last_12_months(data["days"], dt.date.today())
    bio = BIO.format(k=sum(window.values()) // 1000)
    req = urllib.request.Request(
        "https://api.github.com/user",
        data=json.dumps({"bio": bio}).encode(),
        method="PATCH",
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "User-Agent": "profile-stats",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60):
            print(f"bio: {bio}")
    except urllib.error.HTTPError as e:
        print(f"bio left as is ({e.code}: the token needs the user scope)")


def main() -> None:
    data = collect()
    updated = dt.date.today().isoformat()
    OUT.mkdir(exist_ok=True)
    (OUT / "contributions.svg").write_text(contributions(data, updated))
    (OUT / "overview.svg").write_text(overview(data, updated))
    (OUT / "languages.svg").write_text(languages(data, updated))
    write_readme(highlights(data))
    update_bio(data)
    print(json.dumps(data["totals"]))


if __name__ == "__main__":
    main()
