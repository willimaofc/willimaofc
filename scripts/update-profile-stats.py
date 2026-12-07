"""Public-only GitHub analytics. No private contribution data or external SVG services."""
import collections
import datetime as dt
import html
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

USER = "willimaofc"
API = "https://api.github.com"
DAY = dt.timedelta(days=1)
OUT = Path("assets/analytics")
COLORS = {
    "dark": ("#0d1117","#14263a","#29445c","#e2e8f0","#94a3b8","#38bdf8",["#1d2938","#16476b","#176c9c","#199ed4","#67e8f9"]),
    "light": ("#ffffff","#f0f7fc","#c6d8e5","#172b3d","#526579","#0369a1",["#e7edf2","#b8e2f7","#70c5ed","#2695cc","#075985"])
}
def get(path, **params):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    headers = {"Accept":"application/vnd.github+json","User-Agent":"willimaofc-public-analytics","X-GitHub-Api-Version":"2022-11-28"}
    if os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30) as response:
                return json.load(response)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
def paged(path, **params):
    for page in range(1,101):
        items = get(path,per_page=100,page=page,**params)
        if not isinstance(items,list):
            raise ValueError("Unexpected list response")
        yield from items
        if len(items)<100:
            return
    raise ValueError("Pagination limit reached")
def search(kind, query, start, end):
    """Split date ranges when GitHub's 1000-result search ceiling applies."""
    date_field = "author-date" if kind=="commits" else "created"
    q = f"{query} {date_field}:{start.isoformat()}..{end.isoformat()}"
    first = get("/search/"+kind,q=q,per_page=100,page=1)
    if first.get("incomplete_results"):
        raise ValueError("Incomplete GitHub search")
    total = first["total_count"]
    if total>1000:
        if start==end:
            raise ValueError("Search limit exceeded in one day")
        mid = start+(end-start)//2
        return search(kind,query,start,mid)+search(kind,query,mid+DAY,end)
    result = list(first["items"])
    for page in range(2,(total+99)//100+1):
        batch = get("/search/"+kind,q=q,per_page=100,page=page)
        if batch.get("incomplete_results"):
            raise ValueError("Incomplete GitHub search")
        result.extend(batch["items"])
    if len(result)!=total:
        raise ValueError("Search changed during pagination; retry next run")
    return result
def human(actor):
    return isinstance(actor,dict) and actor.get("login","").casefold()==USER.casefold() and actor.get("type","").casefold()!="bot"
def utc_day(value):
    return dt.datetime.fromisoformat(value.replace("Z","+00:00")).astimezone(dt.timezone.utc).date()
def commit_record(item):
    actor=item.get("author")
    repository=item.get("repository") or {}
    commit=item.get("commit") or {}
    author=commit.get("author") or {}
    message=(commit.get("message") or "").splitlines()
    message=message[0] if message else "(no message)"
    if not human(actor) or repository.get("private") is not False:
        return None
    committer=item.get("committer") or {}
    # Do not exclude GitHub's web-flow signing identity; it is not an author.
    if (author.get("name") or "").lower().endswith("[bot]") or (author.get("email") or "").lower().endswith("[bot]@users.noreply.github.com"):
        return None
    return {"sha":item["sha"],"date":utc_day(author["date"]),"timestamp":author["date"],"repo":repository["full_name"],"message":message,"url":item["html_url"]}
def calculate(today, commits, prs, issues):
    try:
        first=today.replace(year=today.year-1)+DAY
    except ValueError:
        first=today.replace(year=today.year-1,day=28)+DAY
    days={first+DAY*i:0 for i in range((today-first).days+1)}
    for date in [c["date"] for c in commits]+prs+issues:
        if date in days:
            days[date]+=1
    longest=run=0
    for count in days.values():
        run=run+1 if count else 0
        longest=max(longest,run)
    date=today if days[today] else today-DAY
    current=0
    while days.get(date,0):
        current+=1
        date-=DAY
    return days,current,longest
def collect(today):
    start=dt.date(2008,1,1)
    query=f"author:{USER} is:public"
    commits={}
    for item in search("commits",query,start,today):
        c=commit_record(item)
        if c:
            commits[c["sha"]]=c
    def issue_dates(kind):
        items=search("issues",query+" is:"+kind,start,today)
        return [utc_day(x["created_at"]) for x in {x["id"]:x for x in items if human(x.get("user"))}.values()]
    prs=issue_dates("pr")
    issues=issue_dates("issue")
    repos=[r for r in paged(f"/users/{USER}/repos",type="owner") if r.get("private") is False]
    langs=collections.Counter()
    for r in repos:
        if not r.get("fork"):
            data=get("/repos/"+r["full_name"]+"/languages")
            for language,size in data.items():
                if not isinstance(size,int) or size<0:
                    raise ValueError("Invalid language response")
                langs[language]+=size
    commits=sorted(commits.values(),key=lambda x:x["timestamp"],reverse=True)
    days,current,longest=calculate(today,commits,prs,issues)
    return dict(commits=commits,prs=len(prs),issues=len(issues),repos=len(repos),stars=sum(r["stargazers_count"] for r in repos),langs=langs,days=days,current=current,longest=longest,today=today)
def esc(x): return html.escape(str(x),quote=True)
def render(data,theme):
    bg,panel,border,fg,muted,accent,heat=COLORS[theme]
    svg=[]
    def rect(x,y,w,h,fill,stroke="none",rx=0):
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}"/>')
    def text(x,y,value,size=14,color=None,weight="normal",anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color or fg}" font-weight="{weight}" text-anchor="{anchor}">{esc(value)}</text>')
    def label(x,y,value): text(x,y,value,12,muted)
    rect(1,1,918,599,bg,border,14)
    text(26,36,"GITHUB / ACTIVITY OVERVIEW",23,accent,"bold")
    label(26,57,"Public activity · Authored commits, opened pull requests and issues")
    if data is None:
        text(26,102,"Awaiting first successful GitHub API synchronization",18,fg,"bold")
        label(26,130,"No estimated or invented metrics.")
        for idx,title in enumerate(["COMMITS","PULL REQUESTS","ISSUES","CONTRIBUTIONS","PUBLIC REPOS","STARS"]):
            x=26+(idx%3)*294;y=160+(idx//3)*90
            rect(x,y,280,75,panel,border,8);label(x+14,y+22,title);text(x+14,y+53,"—",26,accent,"bold")
        label(26,370,"Contribution calendar, streak and languages will appear after synchronization.")
        height=405
    else:
        metrics=[("COMMITS",len(data["commits"])),("PULL REQUESTS",data["prs"]),("ISSUES",data["issues"]),("PUBLIC CONTRIBUTIONS",len(data["commits"])+data["prs"]+data["issues"]),("PUBLIC REPOS",data["repos"]),("STARS",data["stars"])]
        for idx,(title,value) in enumerate(metrics):
            x=26+(idx%3)*294;y=75+(idx//3)*83
            rect(x,y,280,70,panel,border,8);label(x+14,y+21,title);text(x+14,y+52,f"{value:,}",25,accent,"bold")
        text(26,260,"CONTRIBUTION ACTIVITY / LAST 12 MONTHS",17,accent,"bold")
        days=data["days"]; first=min(days); sunday=first-dt.timedelta(days=(first.weekday()+1)%7)
        lastmonth=None
        for day,count in days.items():
            offset=(day-sunday).days;col,row=divmod(offset,7);x=32+col*16;y=293+row*14
            if day.month!=lastmonth and (lastmonth is None or col>0):
                label(x,284,day.strftime("%b"));lastmonth=day.month
            level=0 if count==0 else min(4,1+(count-1)//3)
            svg.append(f'<rect x="{x}" y="{y}" width="12" height="11" rx="2" fill="{heat[level]}"><title>{day.isoformat()}: {count} public events</title></rect>')
        label(32,410,f'{sum(days.values()):,} contributions in period')
        label(350,410,f'Current streak: {data["current"]} days')
        label(640,410,f'Longest streak: {data["longest"]} days')
        text(26,449,"LANGUAGES / PUBLIC NON-FORK REPOSITORIES",17,accent,"bold")
        langs=collections.Counter(data["langs"]); total=sum(langs.values()); palette=["#3572a5","#e34c26","#563d7c","#89e051","#5391fe","#64748b"]
        groups=langs.most_common(5)
        if total>sum(n for _,n in groups):
            groups.append(("Other",total-sum(n for _,n in groups)))
        x=26
        for i,(name,n) in enumerate(groups):
            width=868*n/total if total else 0
            rect(x,465,width,14,palette[i],rx=2);x+=width
            lx=26+(i%3)*294;ly=507+(i//3)*22
            rect(lx,ly-10,10,10,palette[i],rx=2);text(lx+16,ly,f"{name[:28]} · {100*n/total:.1f}%",12)
        if not groups: label(26,482,"No language bytes reported")
        label(26,569,"GitHub REST API · Default-branch indexed commits · UTC · Updated "+data["today"].isoformat())
        label(26,587,"Contributions = commits + opened PRs + opened issues; not the native GitHub calendar.")
        height=600
    # Fit the empty-state border to its shorter viewBox.
    if data is None:
        svg[0]=svg[0].replace('height="599"','height="404"')
    result=f'<svg xmlns="http://www.w3.org/2000/svg" width="920" height="{height}" viewBox="0 0 920 {height}" role="img"><title>Public GitHub activity dashboard</title><g font-family="Arial, sans-serif">{"".join(svg)}</g></svg>\n'
    ET.fromstring(result)
    return result
def self_test():
    today=dt.date(2026,12,6)
    sample={"sha":"123456789","html_url":"https://github.com/willimaofc/test/commit/123456789","repository":{"private":False,"full_name":"willimaofc/test"},"author":{"login":USER,"type":"User"},"commit":{"author":{"date":"2026-12-05T12:00:00Z","name":"Wilton"},"message":"test <&>"}}
    c=commit_record(sample)
    assert c and c["date"]==today-DAY
    assert commit_record(dict(sample,author={"login":"github-actions[bot]","type":"Bot"})) is None
    assert commit_record(dict(sample,repository={"private":True})) is None
    days,current,longest=calculate(today,[c],[today-DAY*2],[])
    assert current==2 and longest==2 and sum(days.values())==2
    assert calculate(today,[],[],[])[1:]==(0,0)
    assert calculate(dt.date(2024,2,29),[],[],[])[1:]==(0,0)
    data=dict(commits=[c],prs=1,issues=0,repos=1,stars=0,langs={"Python":80,"CSS":20},days=days,current=current,longest=longest,today=today)
    for theme in COLORS:
        assert esc("<&>") == "&lt;&amp;&gt;"
        assert "RECENT PUBLIC COMMITS" not in render(data,theme)
        ET.fromstring(render(None,theme))
    assert len(compact_cards(data)) == 6
    print("Self-tests passed: date window, streak, bot and private filtering, escaping and SVG validity.")

def compact_cards(data):
    palette={"HTML":"#e34c26","CSS":"#563d7c","Python":"#3572a5","JavaScript":"#f1e05a","Ruby":"#701516"}
    counts=[len(data["commits"]),data["prs"],data["issues"],len(data["commits"])+data["prs"]+data["issues"],data["repos"],data["stars"]]
    total=sum(data["langs"].values())
    langs=collections.Counter(data["langs"]).most_common(5)
    other=total-sum(n for _,n in langs)
    if other:
        langs.append(("Other",other))
    outputs={}
    for theme in COLORS:
        bg,panel,border,fg,muted,accent,_=COLORS[theme]
        for kind,height in [("overview",184),("activity",136),("languages",160)]:
            parts=[f'<rect x="1" y="1" width="438" height="{height-2}" rx="12" fill="{bg}" stroke="{border}"/>',f'<path d="M16 1H96" stroke="{accent}" stroke-width="2"/>']
            def txt(x,y,value,size=13,color=None,weight="normal"):
                parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color or fg}" font-weight="{weight}">{esc(value)}</text>')
            if kind=="overview":
                txt(18,27,"PUBLIC ACTIVITY",12,accent,"bold")
                for i,(label,value) in enumerate(zip(["Commits","Pull requests","Issues","Contributions","Repositories","Stars"],counts)):
                    x=18+i%3*140;y=47+i//3*67
                    txt(x,y+23,f"{value:,}",26,fg,"bold")
                    txt(x,y+40,label,11,muted)
            elif kind=="activity":
                txt(18,27,"CONSISTENCY / 12 MONTHS",12,accent,"bold")
                for i,(label,value) in enumerate(zip(["Contributions","Current streak","Best streak"],[sum(data["days"].values()),data["current"],data["longest"]])):
                    txt(18+i*140,76,str(value)+("d" if i else ""),28,fg,"bold")
                    txt(18+i*140,97,label,11,muted)
                txt(18,122,"UTC · public indexed events",10,muted)
            else:
                txt(18,27,"LANGUAGE DISTRIBUTION",12,accent,"bold")
                x=18
                for i,(name,n) in enumerate(langs):
                    pct=100*n/total if total else 0
                    width=404*pct/100
                    color=palette.get(name,"#64748b")
                    parts.append(f'<rect x="{x:.3f}" y="43" width="{width:.3f}" height="10" fill="{color}"/>')
                    x+=width
                    lx=18+i%2*206;ly=77+i//2*24
                    parts.append(f'<circle cx="{lx+4}" cy="{ly-4}" r="4" fill="{color}"/>')
                    txt(lx+14,ly,f"{name[:23]} · {pct:.1f}%",12)
                if not langs:
                    txt(18,77,"No language bytes reported",12,muted)
            svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="440" height="{height}" viewBox="0 0 440 {height}"><title>{kind}</title><g font-family="Arial,sans-serif">{"".join(parts)}</g></svg>\n'
            ET.fromstring(svg)
            outputs[f"{kind}-{theme}"]=svg
    return outputs

def update_readme(data, outputs):
    import hashlib
    start,end="<!-- ANALYTICS:START -->","<!-- ANALYTICS:END -->"
    def picture(kind):
        def url(theme):
            key=f"{kind}-{theme}"
            return f'./assets/analytics/{key}.svg?v='+hashlib.sha256(outputs[key].encode()).hexdigest()[:12]
        return f'<picture><source media="(prefers-color-scheme: light)" srcset="{url("light")}"/><img src="{url("dark")}" width="440" alt="{kind}"/></picture>'
    for filename,en in [("README.md",False),("README.en.md",True)]:
        stamp=("Last successful synchronization" if en else "Última sincronização bem-sucedida")+": "+data["synced_at"]+" UTC"
        lines=[start,"",'<div align="center">',*["  "+picture(k) for k in ("overview","activity","languages")],'  <br/>','  <img src="https://komarev.com/ghpvc/?username=willimaofc&amp;label=Profile%20Views&amp;color=0369a1&amp;style=flat-square" alt="Profile views"/>',"</div>","",f"*{stamp}*","",end]
        path=Path(filename)
        text=path.read_text(encoding="utf-8")
        if text.count(start)!=1 or text.count(end)!=1 or text.index(start)>text.index(end):
            raise ValueError("Invalid analytics markers")
        path.write_text(text[:text.index(start)]+"\n".join(lines)+text[text.index(end)+len(end):],encoding="utf-8")

def main():
    self_test()
    if "--test" in sys.argv:
        return
    today=dt.datetime.now(dt.timezone.utc).date()
    data=None if "--placeholder" in sys.argv else collect(today)
    if data is not None:
        data["synced_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")
    if data is None:
        raise ValueError("Live data required; existing cards preserved")
    outputs=compact_cards(data)
    OUT.mkdir(parents=True,exist_ok=True)
    for theme,content in outputs.items():
        (OUT/f"{theme}.svg").write_text(content,encoding="utf-8")
    if data is not None:
        update_readme(data, outputs)
        print(f'Public totals: {len(data["commits"])} commits, {data["prs"]} PRs, {data["issues"]} issues')
if __name__=="__main__":
    main()
