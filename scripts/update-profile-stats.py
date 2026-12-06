import collections, datetime, html, json, os, urllib.request
from pathlib import Path

USER = "willimaofc"
def get(url):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-stats"}
    if os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.load(r)

repos = []
for page in range(1, 101):
    batch = get(f"https://api.github.com/users/{USER}/repos?type=owner&per_page=100&page={page}")
    repos.extend(r for r in batch if not r["private"])
    if len(batch) < 100:
        break
langs = collections.Counter(r["language"] for r in repos if r["language"])
stars = sum(r["stargazers_count"] for r in repos)
forks = sum(r["forks_count"] for r in repos)
date = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
def esc(s): return html.escape(str(s))
def render(n, stars, forks, langs, date):
    cards = "".join(f'<rect x="{x}" y="53" width="170" height="74" rx="8" fill="#10263c" stroke="#29445c"/><text x="{x+14}" y="75" fill="#9fb6ca" font-size="12">{label}</text><text x="{x+14}" y="106" fill="#67e8f9" font-size="27" font-weight="bold">{value}</text>' for x,label,value in [(22,"PUBLIC REPOS",n),(207,"STARS",stars),(392,"FORKS",forks)])
    rows = "".join(f'<text x="610" y="{y}" font-size="13" fill="#e2e8f0">{esc(name)}</text><rect x="700" y="{y-11}" width="{max(1,150*count/max(1,sum(langs.values()))):.1f}" height="9" rx="4" fill="#38bdf8"/><text x="878" y="{y}" text-anchor="end" fill="#94a3b8" font-size="12">{count}</text>' for y,(name,count) in zip(range(79,176,23),langs.most_common(5)))
    if not rows: rows = '<text x="610" y="79" fill="#94a3b8" font-size="13">No classified languages</text>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="230" viewBox="0 0 920 230" role="img"><title>Public GitHub repository statistics</title><rect width="920" height="230" rx="12" fill="#0d1117" stroke="#29445c"/><g font-family="Arial, sans-serif"><text x="22" y="32" font-size="19" font-weight="bold" fill="#38bdf8">GITHUB / PUBLIC OVERVIEW</text>{cards}<text x="610" y="32" font-size="16" font-weight="bold" fill="#38bdf8">PRIMARY LANGUAGES</text><text x="610" y="49" font-size="11" fill="#94a3b8">By repository count</text>{rows}<path d="M22 191H898" stroke="#29445c"/><text x="22" y="213" font-size="12" fill="#94a3b8">Public repositories only · GitHub API · Updated {esc(date)} UTC</text></g></svg>\n'
Path("assets/github-stats.svg").write_text(render(len(repos),stars,forks,langs,date),encoding="utf-8")
