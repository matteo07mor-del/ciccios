"""Archivio news per la scheda News della dashboard (giornale digitale).

Gira su GitHub ogni 20 minuti (workflow news.yml) in modo INCREMENTALE:
- riparte dall'archivio esistente (docs/news.json) e scarica solo le notizie recenti
  (ultime 24 ore); la ricerca a 7 giorni si fa solo se l'archivio manca o e' vecchio;
- docs/news.json      = archivio completo degli ultimi 7 giorni (primo avvio dell'app);
- docs/news-latest.json = solo le notizie delle ultime 6 ore (file piccolo, letto dall'app
  quando ha gia' in cache le notizie precedenti).
La classificazione resta in news.js.
"""
import calendar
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
MARKET_QUERIES = [  # notizie generali di mercato: nessun evento specifico cercato apposta
    '(Nasdaq OR "Wall Street" OR "S&P 500" OR "stock market") when:2d',
    '(earnings OR guidance OR analyst OR outlook) stocks when:7d',
    '(merger OR acquisition OR launch OR unveils OR deal OR lawsuit) stock when:7d',
]
MARKET_FEEDS = [
    ("https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en", "Google News", True),
    ("https://feeds.finance.yahoo.com/rss/2.0/headline?s=QQQ,SPY,DIA,%5EIXIC,%5EGSPC&region=US&lang=en-US", "Yahoo Finance", False),
]
MAX_AGE_S = 7 * 86400
OUT = os.path.join("docs", "news.json")
OUT_LATEST = os.path.join("docs", "news-latest.json")
LATEST_S = 6 * 3600          # finestra del file "ultime notizie"
FULL_REFRESH_S = 24 * 3600   # oltre questa eta' dell'archivio si rifa' la ricerca a 7 giorni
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


def plain(html):
    txt = re.sub(r"<[^>]+>", " ", html or "")
    for a, b in (("&amp;", "&"), ("&quot;", '"'), ("&#39;", "'"), ("&lt;", "<"), ("&gt;", ">"), ("&nbsp;", " ")):
        txt = txt.replace(a, b)
    return re.sub(r"\s+", " ", txt).strip()


MEDIA = "{http://search.yahoo.com/mrss/}content"


def rss_items(raw, sym, limit=40, strip_source=True, default_source=None):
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
        summary = plain(it.findtext("description"))
        if summary.lower().startswith(title.lower()[:40]):
            summary = ""          # Google News ripete il titolo
        media = it.find(MEDIA)
        if media is None:
            media = it.find("enclosure")
        img = media.get("url") if media is not None and (media.get("url") or "").startswith("http") else None
        out.append({"title": title, "link": (it.findtext("link") or "").strip(),
                    "source": (src.text if src is not None and src.text else default_source
                               or ("Yahoo Finance" if not strip_source else "Google News")),
                    "summary": summary[:320], "img": img, "t": t, "sym": sym})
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
        lists = (d.get("screeners") or {}).get("lists") or {}
        tops = [r["symbol"] for rows in lists.values() for r in rows[:5] if r.get("qualified")]
        syms = tops + syms
    except Exception:
        pass
    try:
        syms += json.load(open("config.json", encoding="utf-8")).get("news_watch", [])
    except Exception:
        pass
    return list(dict.fromkeys(s.upper() for s in syms))[:30]


def load_archive():
    try:
        with open(OUT, encoding="utf-8") as f:
            d = json.load(f)
        updated = calendar.timegm(time.strptime(d.get("updated", ""), "%Y-%m-%dT%H:%M:%SZ"))
        return d.get("items", []), updated
    except Exception:
        return [], 0


def key_of(n):
    return re.sub(r"[^a-z0-9 ]", "", n["title"].lower())[:80]


def main():
    syms = watchlist()
    old, updated = load_archive()
    full = not old or time.time() - updated > FULL_REFRESH_S
    win = "7d" if full else "1d"           # incrementale: solo le ultime 24 ore
    jobs = []
    for s in syms:
        jobs += [lambda s=s: yahoo(s),
                 lambda s=s: google(name_q(s) + f" when:{win}", s),
                 lambda s=s: google(name_q(s) + f" stock when:{win}", s)]
    queries = MARKET_QUERIES if full else [q.replace("when:7d", "when:1d").replace("when:2d", "when:1d") for q in MARKET_QUERIES]
    jobs += [lambda q=q: google(q, None) for q in queries]
    jobs += [lambda u=u, n=n, st=st: rss_items(get(u), None, strip_source=st, default_source=n) for u, n, st in MARKET_FEEDS]
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(lambda f: f(), jobs))
    cutoff = (time.time() - MAX_AGE_S) * 1000
    seen = {}
    new = 0
    old_keys = {key_of(n) for n in old if n.get("title")}
    # prima l'archivio, poi le notizie appena scaricate (che aggiungono ticker/immagine/riassunto)
    for n in list(old) + [x for r in res for x in r]:
        if not n.get("title") or not isinstance(n.get("t"), (int, float)) or n["t"] < cutoff:
            continue
        key = key_of(n)
        prev = seen.get(key)
        if not prev:
            seen[key] = n
            new += key not in old_keys
        else:  # unisce le informazioni: ticker, immagine, riassunto
            for k in ("sym", "img", "summary"):
                if n.get(k) and not prev.get(k):
                    prev[k] = n[k]
    items = sorted(seen.values(), key=lambda n: -n["t"])[:1200]
    # nessuna novita' (stesse notizie, stessi dettagli): non riscrive i file, cosi' GitHub non fa commit
    def sig(lst):
        return sorted((key_of(n), n.get("sym"), bool(n.get("img")), bool(n.get("summary"))) for n in lst)
    if not full and old and sig(items) == sig([n for n in old if n.get("title") and isinstance(n.get("t"), (int, float)) and n["t"] >= cutoff][:1200]):
        print(f"Nessuna notizia nuova ({len(items)} in archivio): file invariati")
        return
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    latest_cut = (time.time() - LATEST_S) * 1000
    os.makedirs("docs", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updated": now_iso, "watch": syms, "items": items}, f, ensure_ascii=False, separators=(",", ":"))
    with open(OUT_LATEST, "w", encoding="utf-8") as f:
        json.dump({"updated": now_iso, "since": int(latest_cut), "watch": syms,
                   "items": [n for n in items if n["t"] >= latest_cut]}, f, ensure_ascii=False, separators=(",", ":"))
    ok = sum(1 for r in res if r)
    print(f"{'Completo' if full else 'Incrementale'}: {len(items)} notizie in archivio, {new} nuove, "
          f"{ok}/{len(jobs)} richieste riuscite in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
