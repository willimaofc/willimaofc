"""Synchronize public, non-expired Credly badges in both profile READMEs."""
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit

SLUG = "wilton-lima.8c477e15"
ROOT = f"https://www.credly.com/users/{SLUG}/badges.json"
PROFILE = f"https://www.credly.com/users/{SLUG}/badges/credly"
CACHE = Path("data/credly-public.json")
START = "<!-- CREDLY:START -->"
END = "<!-- CREDLY:END -->"

def allowed(url, host, prefix="/"):
    p = urlsplit(url)
    return p.scheme == "https" and p.netloc == host and p.path.startswith(prefix)

def fetch_all():
    url, seen, badges = ROOT, set(), []
    while url:
        if url in seen or len(seen) >= 100 or not allowed(url, "www.credly.com", f"/users/{SLUG}/badges.json"):
            raise ValueError("Unexpected Credly pagination URL")
        seen.add(url)
        for attempt in range(3):
            try:
                request = urllib.request.Request(url, headers={"Accept":"application/json", "User-Agent":"Mozilla/5.0 (compatible; profile-credential-sync/1.0)"})
                with urllib.request.urlopen(request, timeout=25) as response:
                    if not allowed(response.geturl(), "www.credly.com", f"/users/{SLUG}/badges.json"):
                        raise ValueError("Unexpected redirect")
                    payload = json.load(response)
                break
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
        if not isinstance(payload.get("data"), list):
            raise ValueError("Unexpected Credly response")
        badges.extend(payload["data"])
        nxt = (payload.get("metadata") or {}).get("next_page_url")
        url = urljoin(ROOT, nxt) if nxt else None
    return badges

def normalize(b):
    if b.get("public") is False or b.get("is_private_badge") or str(b.get("state","accepted")).lower() not in {"accepted","active"}:
        return None
    if b.get("expired") is True or b.get("is_expired") is True or b.get("revoked") is True:
        return None
    template = b.get("badge_template") or {}
    name = template.get("name")
    ident = str(b.get("id",""))
    if not isinstance(name,str) or not name.strip() or not re.fullmatch(r"[0-9a-fA-F-]{36}",ident):
        return None
    # Distinguish explicitly non-expiring badges from an unknown schema.
    if "expires_at_date" not in b and "expires_at" not in b:
        raise ValueError("Missing expiration fields")
    expiry = b.get("expires_at_date") or b.get("expires_at")
    if expiry:
        expiry = dt.date.fromisoformat(str(expiry)[:10]).isoformat()
    else:
        expiry = None
    entities = (b.get("issuer") or template.get("issuer") or {}).get("entities") or []
    primary = next((x for x in entities if x.get("primary")), entities[0] if entities else {})
    issuer = (primary.get("entity") or {}).get("name") or "Credly"
    image = b.get("image_url") or template.get("image_url") or (template.get("image") or {}).get("url")
    if not isinstance(image,str) or not allowed(image,"images.credly.com"):
        image = None
    # AZ-900 already has its own personal Microsoft Learn verification link.
    if "azure fundamentals" in name.casefold() and "microsoft" in issuer.casefold():
        return None
    return {"name":name,"issuer":issuer,"expires":expiry,"url":f"https://www.credly.com/badges/{ident}/public_url","image":image}

def active(items, today):
    return [b for b in items if not b["expires"] or dt.date.fromisoformat(b["expires"]) > today]

def render(items, en, today, source):
    rows = []
    e = lambda value: html.escape(str(value), quote=True)
    for b in active(items,today):
        name, issuer = e(b["name"]), e(b["issuer"])
        url = e(b["url"])
        expiry = b["expires"]
        validity = (("Valid until " if en else "Válida até ") + dt.date.fromisoformat(expiry).strftime("%d/%m/%Y")) if expiry else ("No expiration specified" if en else "Sem expiração informada")
        image = f'<img src="{e(b["image"])}" width="105" alt="{name}"/><br/>' if b["image"] else ""
        rows.append(f'<td width="33%" align="center" valign="top"><a href="{url}">{image}<strong>{name}</strong></a><br/>{issuer}<br/><sub>{validity}</sub></td>')
    table = "\n".join("<tr>"+"".join(rows[i:i+3])+"</tr>" for i in range(0,len(rows),3))
    note = ""
    if source != "live":
        note = "\n\n*Last available data; live verification pending.*" if en else "\n\n*Últimos dados disponíveis; verificação online pendente.*"
    body = "<table>\n"+table+"\n</table>" if rows else ("No active public badges currently available." if en else "Nenhuma credencial pública vigente disponível no momento.")
    return body + note

def replace(text, body):
    if text.count(START)!=1 or text.count(END)!=1 or text.index(START)>text.index(END):
        raise ValueError("Missing or duplicated Credly markers")
    return text[:text.index(START)+len(START)]+"\n"+body+"\n"+text[text.index(END):]

def self_test():
    today = dt.date(2026,12,6)
    example = {"id":"12345678-1234-1234-1234-123456789abc","public":True,"state":"accepted","expires_at_date":"2027-12-03","badge_template":{"name":"EDR <Basic>","image_url":"https://images.credly.com/test.png"},"issuer":{"entities":[{"primary":True,"entity":{"name":"Acronis"}}]}}
    b=normalize(example)
    assert b and len(active([b],today))==1
    assert not active([dict(b,expires="2026-12-06")],today)
    assert not active([dict(b,expires="2026-11-12")],today)
    assert active([dict(b,expires=None)],today)
    assert normalize(dict(example,state="revoked")) is None
    assert normalize(dict(example,public=False)) is None
    assert "&lt;Basic&gt;" in render([b],False,today,"live")
    assert replace("a"+START+"old"+END+"z","new")=="a"+START+"\nnew\n"+END+"z"
    print("Credential filter tests passed.")

def main():
    today=dt.datetime.now(dt.timezone.utc).date()
    source="live"
    try:
        raw=fetch_all()
        items=[b for x in raw if (b:=normalize(x)) is not None]
        unique={b["url"]:b for b in items}
        items=sorted(unique.values(),key=lambda b:(b["issuer"].casefold(),b["name"].casefold(),b["url"]))
    except Exception as exc:
        # On an outage, keep only previously known, dated, unexpired records.
        # Undated records are hidden until the source can be verified again.
        print(f"::warning::Credly unavailable or schema changed ({type(exc).__name__}); using dated cache.")
        items=json.loads(CACHE.read_text(encoding="utf-8"))["badges"]
        items=[b for b in items if b["expires"]]
        source="cache"
    items=active(items,today)
    updates={}
    for filename,en in [("README.md",False),("README.en.md",True)]:
        path=Path(filename)
        updates[path]=replace(path.read_text(encoding="utf-8"),render(items,en,today,source))
    if source=="live":
        CACHE.write_text(json.dumps({"badges":items},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    for path,content in updates.items():
        path.write_text(content,encoding="utf-8")
    print(f"Visible public Credly badges: {len(items)} ({source}).")

if __name__=="__main__":
    if "--test" in sys.argv:
        self_test()
    else:
        main()
