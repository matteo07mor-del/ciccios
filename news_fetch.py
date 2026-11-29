"""Archivio news per la scheda News della dashboard.

Gira su GitHub ogni 20 minuti (workflow news.yml): scarica le notizie degli ultimi 7 giorni
da Google News e Yahoo Finance per i titoli seguiti e per tutto il mercato, e le salva in
docs/news.json. Il browser le legge da li' senza proxy, quindi la scheda News ha sempre dati
anche quando i proxy gratuiti non rispondono. La classificazione resta in news.js.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime

DEFAULT_WATCH = ["NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "TSLA", "AVGO"]
NAMES = {  # stessi nomi di news.js
    "NVDA": "Nvidia", "AAPL": "Apple", "MSFT": "Microsoft", "AMZN": "Amazon", "META": "Meta Platforms",
    "GOOGL": "Alphabet Google", "GOOG": "Alphabet Google", "TSLA": "Tesla", "AVGO": "Broadcom", "AMD": "AMD",
    "INTC": "Intel", "NFLX": "Netflix", "COST": "Costco", "ADBE": "Adobe", "CSCO": "Cisco", "QCOM": "Qualcomm",
    "TXN": "Texas Instruments", "MU": "Micron", "PLTR": "Palantir", "ORCL": "Oracle", "CRM": "Salesforce",
    "PYPL": "PayPal", "SBUX": "Starbucks", "PEP": "PepsiCo", "MDLZ": "Mondelez", "CCEP": "Coca-Cola Europacific",
    "VRTX": "Vertex Pharmaceuticals", "CDW": "CDW", "ASML": "ASML", "ARM": "Arm Holdings", "SMCI": "Supermicro",
    "CRWV": "CoreWeave", "NBIS": "Nebius", "TSM": "TSMC", "IBM": "IBM", "DIS": "Disney", "BA": "Boeing",
    "JPM": "JPMorgan", "LLY": "Eli Lilly", "NVO": "Novo Nordisk", "UBER": "Uber", "SHOP": "Shopify", "COIN": "Coinbase",
}
MARKET_QUERIES = [
    '(reinstates OR reinstated OR "returns as CEO" OR "back as CEO" OR "raises guidance" OR "beats estimates" '
    'OR "upgraded to buy" OR buyback) stock when:7d',
    '("cuts guidance" OR "downgraded" OR "CEO resigns" OR "steps down" OR "antitrust probe") stock when:7d',
    '("launches" OR "unveils" OR "product launch" OR "new chip" OR "new model") stock NASDAQ OR NYSE when:7d',
]
MAX_AGE_S = 7 * 86400
OUT = os.path.join("docs", "news.json")
UA = {"User-Agent": "Mozilla/5.0 (compatible; segnali-news/1.0)"}


def get(url, timeout=20):
    for k in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as e:  # rete, 429, ecc.
            if k == 2:
                print(f"  ! {url[:90]}: {e}", file=sys.stderr)
            time.sleep(1.5 * (k + 1))
    return None


def rss_items(raw, sym, limit=40, strip_source=True):
    if not raw:
        return []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        if strip_source:
            title = re.sub(r"\s+-\s+[^-]+$", "", title)
        try:
            t = int(parsedate_to_datetime(it.findtext("pubDate")).timestamp() * 1000)
        except Exception:
            continue
        src = it.find("source")
        out.append({"title": title, "link": (it.findtext("link") or "").strip(),
                    "source": (src.text if src is not None and src.text else "Yahoo Finance" if not strip_source else "Google News"),
                    "t": t, "sym": sym})
        if len(out) >= limit:
            break
    return out


def google(query, sym):
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    return rss_items(get(url), sym)


def yahoo(sym):
    url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(sym)}&region=US&lang=en-US"
    return rss_items(get(url), sym, strip_source=False)


def name_q(sym):
    n = NAMES.get(sym)
    return f'("{n.split()[0]}" OR {sym})' if n else f"({sym} stock)"


def watchlist():
    syms = list(DEFAULT_WATCH)
    try:
        d = json.load(open(os.path.join("docs", "data.json"), encoding="utf-8"))
        syms = [s["symbol"] for s in d.get("open", []) + d.get("pending", [])] + syms
    except Exception:
        pass
    try:
        syms += json.load(open("config.json", encoding="utf-8")).get("news_watch", [])
    except Exception:
        pass
    return list(dict.fromkeys(s.upper() for s in syms))[:30]


def main():
    syms = watchlist()
    jobs = []
    for s in syms:
        jobs += [lambda s=s: yahoo(s),
                 lambda s=s: google(name_q(s) + " when:7d", s),
                 lambda s=s: google(name_q(s) + " (CEO OR guidance OR launch OR unveils OR upgrade OR downgrade) when:7d", s)]
    jobs += [lambda q=q: google(q, None) for q in MARKET_QUERIES]
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(lambda f: f(), jobs))
    cutoff = (time.time() - MAX_AGE_S) * 1000
    seen = {}
    for n in (x for r in res for x in r):
        if not n["title"] or n["t"] < cutoff:
            continue
        key = re.sub(r"[^a-z0-9 ]", "", n["title"].lower())[:80]
        prev = seen.get(key)
        if not prev or (n["sym"] and not prev["sym"]):
            seen[key] = n
    items = sorted(seen.values(), key=lambda n: -n["t"])[:900]
    os.makedirs("docs", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "watch": syms, "items": items},
                  f, ensure_ascii=False, separators=(",", ":"))
    ok = sum(1 for r in res if r)
    print(f"{len(items)} notizie da {ok}/{len(jobs)} richieste in {time.time() - t0:.0f}s -> {OUT}")


if __name__ == "__main__":
    main()
