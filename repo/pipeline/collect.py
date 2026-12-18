#!/usr/bin/env python3
"""Corruption watch collector.

Reads RSS feeds listed in feeds.json, keeps items that look corruption-related, tags
type, stage and place with plain rules (no AI needed for the first version), and
writes data/live-events.json for the map page plus data/review.json for items a person
should check.

Only headline, link, date and the feed's own short summary are read. Nothing else is
fetched from the outlet. Run it a few times a day, not more often.

Usage:  python3 collect.py                 # fetch feeds in feeds.json
        python3 collect.py --file x.xml    # read a saved feed file (for testing)
"""
import json, os, re, sys, time, hashlib, unicodedata, datetime, urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).parent
UA = "CorruptionWatchPrototype/0.1 (contact: andredevera13@gmail.com)"
KEEP_DAYS = 400

# ---- rules --------------------------------------------------------------------
RELEVANT = re.compile(r"\b(corrupt\w*|graft|malversation|plunder|ghost (?:project|flood|road|bridge|school)\w*|kickback\w*|"
    r"over-?pric\w+|anomal\w+|irregularit\w+|commission on audit|\bCOA\b|ombudsman|sandiganbayan|brib\w+|extortion|"
    r"unliquidated|substandard|flood[- ]control|ICI|ghost employee\w*|pork|overprice\w*|PhilGEPS|bid[- ]rigging|"
    r"misuse of (?:funds|public)|illegal(?:ly)? (?:disburse|spend)\w*|falsif\w+)\b", re.I)
CATS = [  # first match wins
    ("Bribery or extortion", r"brib\w+|extortion|kotong|payola"),
    ("Audit finding", r"commission on audit|\bCOA\b|unliquidated|audit"),
    ("Ghost or substandard project", r"ghost|substandard|incomplete project|non-?existent project"),
    ("Procurement irregularity", r"over-?pric\w+|procurement|bidding|bid[- ]rigging|PhilGEPS|contractor"),
    ("Graft or malversation", r"graft|malversation|plunder|kickback|misuse of|corrupt\w*|anomal\w+|irregularit\w+"),
]
STAGES = [  # first match wins, strongest evidence first
    ("Resolved", r"\bconvict\w+|\bacquit\w+|\bdismiss\w+ (?:the )?(?:case|charges?)|\bcleared\b|\bexonerat\w+"),
    ("Charged in court", r"\bcharged\b|\bindict\w+|\barraign\w+|sandiganbayan|\bfiles? (?:graft|plunder|malversation) (?:charges?|case)|\bwarrant\b"),
    ("Complaint filed", r"complaint|\bfiled (?:a )?case|\bpetition\b|\bombudsman\b|\binvestigat\w+|\bprobe\b"),
]
STOP_NAMES = {"real","pilar","rizal","bataan","mabini","talisay","carmen","victoria","santa","san","pio","norte","sur","oriental","occidental","city","island","islands"}

def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\bcity of ([a-z0-9 ]+)", r"\1 city", s)
    s = re.sub(r"\b(sta|sto)\.?(?=\s)", lambda m: "santa" if m.group(1) == "sta" else "santo", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def build_gazetteer(places):
    gaz = {}  # normalized name -> list of (level, c, p, r)
    for c, v in places["cities"].items():
        full = norm(v["n"])                       # e.g. 'quezon city', 'cebu city'
        bare = re.sub(r" city$", "", full)
        gaz.setdefault(full, []).append(("c", c, v["p"], v["r"]))
        if bare != full:                          # also reachable by the bare name, as a weaker match
            gaz.setdefault(bare, []).append(("c", c, v["p"], v["r"]))
    for p, v in places["provs"].items():
        gaz.setdefault(norm(v["n"]), []).append(("p", None, p, v["r"]))
    names = sorted((n for n in gaz if len(n) >= 4 and n not in STOP_NAMES), key=len, reverse=True)
    rx = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(n) for n in names) + r")(?![a-z0-9])")
    return gaz, rx

def find_place(text, gaz, rx, places):
    """Return (r,p,c,confidence). c or p may be None. Uses the most specific unambiguous place."""
    t = " " + norm(text) + " "
    hits = []
    masked = t
    for m in rx.finditer(t):
        hits.append(m.group(1))
    hits = list(dict.fromkeys(hits))
    # drop names fully contained in a longer matched name (e.g. 'quezon' inside 'quezon city')
    hits = [h for h in hits if not any(h != o and h in o for o in hits)]
    provs_mentioned = {p for h in hits for (lv, c, p, r) in gaz[h] if lv == "p"}
    regs_mentioned = {r for h in hits for (lv, c, p, r) in gaz[h]}
    best = None
    for h in hits:
        cands = [x for x in gaz[h] if x[0] == "c"]
        if len(cands) == 1:
            best = cands[0]; conf = "high" if len(gaz[h]) == 1 else "medium"; break
        if len(cands) > 1:
            narrowed = [x for x in cands if x[2] in provs_mentioned]
            if len(narrowed) == 1:
                best = narrowed[0]; conf = "medium"; break
    if best:
        return best[3], best[2], best[1], conf
    for h in hits:
        pc = [x for x in gaz[h] if x[0] == "p"]
        if len(pc) == 1:
            return pc[0][3], pc[0][2], None, "medium"
    return None, None, None, "none"

def first(rules, text, default):
    for name, pat in rules:
        if re.search(pat, text, re.I):
            return name
    return default

# ---- feed handling ----------------------------------------------------------------
def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()

def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    for it in root.iter("item"):
        g = lambda tag: (it.findtext(tag) or "").strip()
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", g("title")))
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", g("description")))[:400]
        try:
            d = parsedate_to_datetime(g("pubDate")).astimezone(datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
        except Exception:
            d = datetime.date.today().isoformat()
        yield dict(title=title, desc=desc, url=g("link"), date=d)

def tokens(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3}

def main():
    places = json.load(open(HERE / "data/places.json"))
    gaz, rx = build_gazetteer(places)
    out_path = Path(os.environ.get("LIVE_OUT_DIR", HERE / "data")) / "live-events.json"  # the map page reads this file
    rev_path = HERE / "data/review.json"
    old = json.load(open(out_path)) if out_path.exists() else {"events": [], "coverage": {}}
    seen = {e["url"] for e in old["events"]} | {u for e in old["events"] for u in e.get("urls", [])}
    events, review, coverage = list(old["events"]), [], dict(old.get("coverage", {}))
    sources = []
    if "--file" in sys.argv:
        sources.append(("Test feed", "National outlet", Path(sys.argv[sys.argv.index("--file") + 1]).read_bytes()))
    else:
        for f in json.load(open(HERE / "feeds.json")):
            try:
                sources.append((f["name"], f["tier"], fetch(f["url"]))); time.sleep(2)
            except Exception as e:
                print("feed failed:", f["name"], e, file=sys.stderr)
    for outlet, tier, xml in sources:
        for it in parse(xml):
            if not it["url"] or it["url"] in seen:
                continue
            seen.add(it["url"])
            text = it["title"] + ". " + it["desc"]
            r, p, c, conf = find_place(text, gaz, rx, places)
            key = c or p
            if key:  # every placed article counts toward 'articles scanned'
                coverage[key] = coverage.get(key, 0) + 1
            if not RELEVANT.search(text):
                continue
            rec = dict(d=it["date"], r=r, p=p, c=c, cat=first(CATS, text, "Graft or malversation"),
                       st=first(STAGES, text, "Allegation"), tier=tier, outlet=outlet, t=it["title"], url=it["url"], urls=[it["url"]], src=1, conf=conf)
            if not p:
                review.append(dict(rec, why="no place found")); continue
            if conf == "medium":
                review.append(dict(rec, why="place needs a check"))
            # merge duplicates: same place, within 3 days, similar headline
            for e in events:
                if e["p"] == p and e.get("c") == c and abs((datetime.date.fromisoformat(e["d"]) - datetime.date.fromisoformat(rec["d"])).days) <= 3:
                    a, b = tokens(e["t"]), tokens(rec["t"])
                    if a and b and len(a & b) / len(a | b) >= 0.5:
                        e["urls"].append(rec["url"]); e["src"] = len(e["urls"]); break
            else:
                rec["id"] = hashlib.sha1(rec["url"].encode()).hexdigest()[:10]
                events.append(rec)
    cut = (datetime.date.today() - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    events = sorted((e for e in events if e["d"] >= cut), key=lambda e: e["d"], reverse=True)
    json.dump(dict(asof=datetime.date.today().isoformat(), sample=False, events=events, coverage=coverage), open(out_path, "w"), separators=(",", ":"))
    json.dump(review, open(rev_path, "w"), indent=1)
    print(f"events: {len(events)}  to review: {len(review)}")

if __name__ == "__main__":
    main()
