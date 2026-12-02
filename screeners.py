#!/usr/bin/env python3
"""Quattro screener a 1-5 sedute (Breakout, Momentum, Reversal, News Catalyst).

Gira ogni 30 minuti durante la seduta USA (workflow scan.yml). Non genera ordini e non modifica lo storico:
scrive solo la sezione "screeners" di docs/data.json.
Durante la seduta l'ultima candela e' parziale: il volume relativo viene proiettato
sull'intera giornata e l'ATR usa solo candele complete.
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import scanner
import news_fetch

ROOT = os.path.dirname(os.path.abspath(__file__))
DEST = os.path.join(ROOT, "docs", "data.json")
NEWS_ARCHIVE = os.path.join(ROOT, "docs", "news.json")
ETORO_FILE = os.path.join(ROOT, "etoro_disponibili.txt")
# Gestione usata SOLO per mostrare costi e risultato netto stimato (nessun filtro sui costi)
TARGET_ATR, STOP_ATR, HOLD_CAL_DAYS = 2.0, 1.5, 7
LIVE_MAX = 45                 # titoli candidati aggiornati live dal browser (docs/live.js)
NEWS_REFRESH_S = 110 * 60     # feed news di tutti i titoli: al massimo ogni ~2 ore (non a ogni scansione)

NAMES = {
    "breakout": "Breakout imminente",
    "momentum": "Momentum",
    "reversal": "Reversal",
    "catalyst": "News Catalyst",
}
# Soglie: le stesse della tabella concordata (orizzonte massimo 5 sedute)
PARAMS = {
    "breakout": {"min_price": 10, "min_avg_volume": 1_000_000, "min_rvol": 1.5, "rsi": [50, 65],
                 "above_sma20_sma50": True, "week_pct": [0, 8], "max_dist_high20_pct": 3, "atr_pct": [2, 6]},
    "momentum": {"min_avg_volume": 1_000_000, "min_rvol": 1.5, "rsi": [55, 70], "day_pct": [1, 5],
                 "week_pct": [3, 10], "above_sma20_sma50": True, "macd_above_signal": True, "min_atr_pct": 2},
    "reversal": {"min_avg_volume": 1_000_000, "max_week_pct": -5, "rsi": [25, 40], "min_rvol": 1.2,
                 "below_or_reclaiming_sma20": True, "macd_hist_improving": True, "atr_pct": [2, 6]},
    "catalyst": {"news_hours": 72, "catalyst_news_required": True, "min_rvol": 1.0,
                 "coherent_price_reaction": True, "min_avg_volume": 1_000_000},
}
NEWS_HOURS = PARAMS["catalyst"]["news_hours"]

# Curva approssimativa del volume cumulato di una seduta USA (minuti dall'apertura -> quota del volume).
# Serve solo a proiettare il volume relativo durante la seduta: e' una stima, non un dato.
VOLUME_CURVE = [(0, 0.0), (30, 0.13), (60, 0.21), (90, 0.28), (120, 0.34), (150, 0.40), (180, 0.45),
                (210, 0.50), (240, 0.55), (270, 0.60), (300, 0.66), (330, 0.73), (360, 0.82), (390, 1.0)]

# Classificazione delle notizie: stesse regole di docs/news.js (peso > 0 favorevole, < 0 sfavorevole)
RULES = [(re.compile(p, re.I), w, label) for p, w, label in [
    (r"\b(reinstat\w*|rehir\w*|comeback)\b|\bback as (ceo|chief|president)\b|\b(returns?|returned|returning)\b.{0,30}\b(as ceo|as chief|ceo|chief executive|to the helm|helm)\b|\b(brings?|brought|bringing)\b.{0,40}\bback\b|\breverses? course\b|reintegrat\w*|torna (alla guida|ceo|al vertice)|ritorno (di|del|al vertice)", 3, "vertice reintegrato"),
    (r"\b(beats?|tops?|surpass\w*|exceed\w*)\b.{0,40}\b(estimates?|expectations?|forecasts?|consensus)\b|sopra le (stime|attese)|batte le stime", 2, "risultati sopra le stime"),
    (r"\b(raises?|lifts?|boosts?|hikes?)\b.{0,30}\b(guidance|outlook|forecast)\b|alza (le stime|la guidance)", 3, "previsioni alzate"),
    (r"\bupgrad\w*\b|promoss\w*|alza il (rating|target)|price target (raised|hike)|raises? (price )?target", 2, "promozione degli analisti"),
    (r"\b(buyback|share repurchase|repurchase program)\b|riacquisto di azioni", 2, "riacquisto di azioni"),
    (r"\b(fda approv\w*|approval from|wins? approval|clears?)\b|approvazione", 2, "approvazione ottenuta"),
    (r"\b(wins?|lands?|secures?|awarded)\b.{0,30}\b(contract|deal|order)\b|\b(partnership|strategic alliance)\b|accordo|commessa", 1, "contratto o accordo"),
    (r"\b(to be acquired|takeover bid|buyout offer|agrees? to be bought)\b|offerta di acquisto|opa\b", 3, "possibile acquisizione"),
    (r"\b(record (revenue|sales|profit)|all-time high)\b|ricavi record", 1, "risultati record"),
    (r"\b(dividend (hike|increase)|raises? dividend)\b|aumenta il dividendo", 1, "dividendo aumentato"),
    (r"\b(launch(es|ed|ing)?|unveil\w*|introduc(es|ed|ing)|debut\w*|rolls? out|rolled out|releas(es|ed|ing)|announc(es|ed|ing) new|showcas\w*|reveal\w*)\b.{0,60}\b(new|next[- ]gen\w*|chips?|models?|products?|devices?|phones?|iphone|ipad|mac|gpus?|processors?|platform|service|ai|agent|feature|cars?|vehicles?|robotaxi|drug|therap\w*|app|console|headset|glasses|software|subscription)\b|\b(launch event|product launch|new product line)\b|nuovo prodotto", 2, "nuovo prodotto"),
    (r"\b(delay\w*|postpon\w*|push(es|ed)? back|scrap\w*|cancel\w*|halt\w*)\b.{0,30}\b(launch|release|rollout|product|model|chip|device)\b|lancio rinviato", -2, "lancio rinviato o cancellato"),
    (r"\b(resign\w*|steps? down|ousted|fired|departure of)\b|dimission\w*", -3, "uscita del vertice"),
    (r"\b(miss(es|ed)?)\b.{0,40}\b(estimates?|expectations?|forecasts?)\b|sotto le (stime|attese)", -2, "risultati sotto le stime"),
    (r"\b(cuts?|lowers?|slashes?|withdraws?)\b.{0,30}\b(guidance|outlook|forecast)\b|taglia le (stime|previsioni)", -3, "previsioni tagliate"),
    (r"\bdowngrad\w*\b|taglia il (rating|target)|price target (cut|lowered)", -2, "bocciatura degli analisti"),
    (r"\b(probe|investigation|subpoena|antitrust|lawsuit|sued|fraud|sec charges?)\b|indagine|causa legale", -2, "indagine o causa legale"),
    (r"\b(recall\w*|outage|breach|hack\w*|export (ban|curbs?|restrictions?))\b|richiamo", -2, "problema operativo o normativo"),
    (r"\b(layoffs?|job cuts?|bankruptcy|chapter 11|going concern)\b|licenziament\w*|fallimento", -2, "tagli o crisi"),
]]


def classify(title):
    score, tags = 0, []
    for rx, w, label in RULES:
        if rx.search(title or ""):
            score += w
            tags.append(label)
    if "lancio rinviato o cancellato" in tags and "nuovo prodotto" in tags:
        tags.remove("nuovo prodotto")
        score -= 2
    return score, tags


def load_etoro():
    """{ticker Yahoo: ticker eToro} dal file etoro_disponibili.txt (righe con # ignorate)."""
    out = {}
    try:
        with open(ETORO_FILE, encoding="utf-8") as f:
            for line in f:
                parts = line.split("#", 1)[0].split()
                if parts:
                    out[parts[0].upper()] = (parts[1] if len(parts) > 1 else parts[0]).upper()
    except OSError:
        pass
    return out


def cost_estimate(price, atr_val, cfg):
    """Costi eToro e risultato netto (EUR) se si chiude all'obiettivo o allo stop. Solo informativo."""
    if not cfg or price <= 0:
        return {}
    tgt = scanner.net_result(price, price + TARGET_ATR * atr_val, cfg, days=HOLD_CAL_DAYS)
    stp = scanner.net_result(price, max(price - STOP_ATR * atr_val, 0.01), cfg, days=HOLD_CAL_DAYS)
    return {"target_price": round(price + TARGET_ATR * atr_val, 2), "stop_price": round(price - STOP_ATR * atr_val, 2),
            "cost_eur": tgt["fees"], "net_target_eur": tgt["net"], "net_stop_eur": stp["net"],
            "position_eur": cfg.get("position_eur")}


def safe_div(a, b):
    return a / b if b else 0.0


# ------------------------------------------------------------------ seduta USA
def session_info(now=None):
    """Stato della seduta di Wall Street (orario di New York, ora legale gestita)."""
    now = now or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        ny = now.astimezone(ZoneInfo("America/New_York"))
    except Exception:  # senza tzdata: considera la seduta chiusa (nessuna proiezione)
        return {"open": False, "minutes": None, "volume_share": 1.0}
    minutes = (ny.hour * 60 + ny.minute) - (9 * 60 + 30)
    is_open = ny.weekday() < 5 and 0 <= minutes < 390
    if not is_open:
        return {"open": False, "minutes": None, "volume_share": 1.0, "ny_date": ny.strftime("%Y-%m-%d")}
    share = 1.0
    for (m0, s0), (m1, s1) in zip(VOLUME_CURVE, VOLUME_CURVE[1:]):
        if m0 <= minutes <= m1:
            share = s0 + (s1 - s0) * (minutes - m0) / (m1 - m0)
            break
    return {"open": True, "minutes": minutes, "volume_share": max(share, 0.05), "ny_date": ny.strftime("%Y-%m-%d")}


def clean_bars(bars):
    """Yahoo a volte restituisce due candele con la stessa data durante la seduta: tiene l'ultima."""
    if not bars:
        return bars
    out = {}
    for b in bars:
        out[b["d"]] = b
    return [out[d] for d in sorted(out)]


# ------------------------------------------------------------------ notizie
def _age_hours(t_ms, now):
    return (now - t_ms / 1000) / 3600


def load_archive_news(symbols, now):
    """Notizie gia' scaricate dal workflow news (docs/news.json), ultime NEWS_HOURS ore."""
    try:
        with open(NEWS_ARCHIVE, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
    except (OSError, ValueError):
        return []
    out = []
    for n in items:
        t = n.get("t")
        if not isinstance(t, (int, float)) or not 0 <= _age_hours(t, now) <= NEWS_HOURS:
            continue
        sym = n.get("sym")
        if sym in symbols:
            out.append(n)
    return out


def fetch_symbol_news(symbols, workers=8):
    """Notizie recenti per ogni titolo dell'universo (feed RSS di Yahoo Finance)."""
    def one(sym):
        try:
            return news_fetch.yahoo(sym)
        except Exception:
            return []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        res = list(ex.map(one, symbols))
    return [n for r in res for n in (r or [])]


def news_by_symbol(symbols, fetch_live=True, previous=None):
    """previous: notizie gia' classificate della scansione precedente ({ticker: [notizie]}),
    riusate quando il feed di tutti i titoli non viene riscaricato."""
    now = time.time()
    symset = set(symbols)
    items = load_archive_news(symset, now)
    for sym, lst in (previous or {}).items():
        if sym in symset:
            items += [dict(n, sym=sym) for n in lst
                      if isinstance(n.get("t"), (int, float)) and 0 <= _age_hours(n["t"], now) <= NEWS_HOURS]
    live_ok = 0
    if fetch_live:
        live = fetch_symbol_news(sorted(symset))
        live_ok = len(live)
        items += [n for n in live if isinstance(n.get("t"), (int, float)) and 0 <= _age_hours(n["t"], now) <= NEWS_HOURS]
    out, seen = {}, set()
    for n in sorted(items, key=lambda x: -x["t"]):
        key = (n.get("sym"), re.sub(r"[^a-z0-9 ]", "", (n.get("title") or "").lower())[:80])
        if not n.get("sym") or not n.get("title") or key in seen:
            continue
        seen.add(key)
        score, tags = classify(n["title"])
        out.setdefault(n["sym"], []).append({
            "title": n["title"][:220], "link": n.get("link", ""), "source": n.get("source", ""),
            "t": n["t"], "score": score, "tags": tags})
    return out, live_ok


# ------------------------------------------------------------------ stato per il live
def _rsi_state(closes, n=14):
    """Medie di Wilder (rialzi, ribassi) all'ultima barra: stesso calcolo di scanner.rsi_series."""
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    ag, al = g / n, l / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    return ag, al


def live_state(bars, session):
    """Indicatori alla fine dell'ultima seduta COMPLETA, in forma compatta: il browser
    (docs/live.js) ci aggiunge la quotazione live e ricalcola i filtri con le stesse formule
    di evaluate() senza riscaricare lo storico."""
    partial = bool(session.get("open")) and bars[-1]["d"] == session.get("ny_date")
    base = bars[:-1] if partial else bars
    if len(base) < 210:
        return None
    c = [b["c"] for b in base]
    v = [b["v"] for b in base]
    ag, al = _rsi_state(c)
    macd, signal = scanner.macd_series(c)
    r6 = lambda x: round(x, 6)
    return {
        "d": base[-1]["d"],                                   # data dell'ultima seduta completa
        "c1": r6(c[-1]), "c5": r6(c[-5]), "c20": r6(c[-20]),  # chiusure per giorno, settimana, 20g
        "s19": r6(sum(c[-19:])), "s49": r6(sum(c[-49:])), "s199": r6(sum(c[-199:])),
        "sma20b": r6(sum(c[-20:]) / 20),                      # SMA20 della seduta precedente (Reversal)
        "h20": r6(max(b["h"] for b in base[-20:])),           # massimo delle 20 sedute precedenti
        "av": round(sum(v[-20:]) / 20, 1),                    # volume medio 20 sedute
        "atr": r6(scanner.atr(base, 14)),                     # ATR su candele complete
        "ag": r6(ag), "al": r6(al), "rsi": round(100.0 if al == 0 else 100 - 100 / (1 + ag / al), 4),
        "e12": r6(scanner.ema_series(c, 12)[-1]), "e26": r6(scanner.ema_series(c, 26)[-1]),
        "sig": r6(signal[-1]), "hist": r6(macd[-1] - signal[-1]),
    }


# ------------------------------------------------------------------ valutazione
def evaluate(sym, bars, bench_by_date, news=None, session=None, cfg=None):
    session = session or {"open": False, "volume_share": 1.0}
    if not bars or len(bars) < 210:
        return None
    partial = bool(session.get("open")) and bars[-1]["d"] == session.get("ny_date")
    if partial and (session.get("minutes") or 0) < 30:
        # primi 30 minuti: candela troppo giovane per proiettare i volumi, si usa la seduta precedente
        bars, partial = bars[:-1], False
    c = [b["c"] for b in bars]
    v = [b["v"] for b in bars]
    last = bars[-1]
    complete = bars[:-1] if partial else bars       # candele concluse (per l'ATR)

    s20, s50, s200 = scanner.sma(c, 20), scanner.sma(c, 50), scanner.sma(c, 200)
    r = scanner.rsi_series(c)
    macd, signal = scanner.macd_series(c)
    hist, hist_prev = macd[-1] - signal[-1], macd[-2] - signal[-2]

    avgvol = scanner.sma(v[-21:-1], 20)                       # media 20 sedute precedenti
    share = session["volume_share"] if partial else 1.0
    rvol = safe_div(v[-1] / share, avgvol)                     # proiettato se la seduta e' in corso

    day = (safe_div(c[-1], c[-2]) - 1) * 100
    week = (safe_div(c[-1], c[-6]) - 1) * 100                  # 5 sedute
    ret20 = (safe_div(c[-1], c[-21]) - 1) * 100
    high20 = max(b["h"] for b in bars[-21:-1])                 # resistenza: massimo 20 sedute precedenti
    dist_high = (high20 - c[-1]) / high20 * 100                # negativo = gia' sopra il massimo
    atr_val = scanner.atr(complete, 14)
    atr_pct = atr_val / c[-1] * 100

    rel = None
    d61 = bars[-61]["d"] if len(bars) >= 61 else None
    if d61 in bench_by_date and last["d"] in bench_by_date:
        rel = ((c[-1] / c[-61] - 1) - (bench_by_date[last["d"]] / bench_by_date[d61] - 1)) * 100

    news = news or []
    cat_news = [n for n in news if n["score"] != 0]
    news_score = sum(n["score"] for n in cat_news)
    if news_score > 0:
        coherent = day >= 0
    elif news_score < 0:
        coherent = day <= 0
    else:
        coherent = False

    base = {
        "symbol": sym, "price": round(c[-1], 2), "date": last["d"], "partial": partial,
        "day_pct": round(day, 2), "week_pct": round(week, 2), "return_20d_pct": round(ret20, 2),
        "relative_60d_pct": round(rel, 2) if rel is not None else None,
        "rsi": round(r[-1], 1), "rsi_prev": round(r[-2], 1),
        "sma20": round(s20, 2), "sma50": round(s50, 2), "sma200": round(s200, 2),
        "volume_ratio": round(rvol, 2), "avg_volume": round(avgvol), "atr_pct": round(atr_pct, 2),
        "high20": round(high20, 2), "distance_high20_pct": round(dist_high, 2),
        "macd": round(macd[-1], 4), "macd_hist": round(hist, 4), "macd_hist_prev": round(hist_prev, 4),
        "news_count": len(news), "catalyst_count": len(cat_news), "news_score": news_score,
        "news": news[:5], "atr": round(atr_val, 2),
        **cost_estimate(c[-1], atr_val, cfg),
    }
    above = c[-1] > s20 and c[-1] > s50
    checks = {
        "breakout": [
            ("Prezzo > 10 $", c[-1] > 10),
            ("Volume medio > 1M", avgvol > 1e6),
            ("Volume relativo > 1,5", rvol > 1.5),
            ("RSI 50-65", 50 <= r[-1] <= 65),
            ("Prezzo sopra SMA20 e SMA50", above),
            ("Settimana tra 0% e +8%", 0 <= week <= 8),
            ("Entro 3% dal massimo a 20 giorni", dist_high < 3),
            ("ATR tra 2% e 6%", 2 <= atr_pct <= 6),
        ],
        "momentum": [
            ("Volume medio > 1M", avgvol > 1e6),
            ("Volume relativo > 1,5", rvol > 1.5),
            ("RSI 55-70", 55 <= r[-1] <= 70),
            ("Giorno tra +1% e +5%", 1 <= day <= 5),
            ("Settimana tra +3% e +10%", 3 <= week <= 10),
            ("Prezzo sopra SMA20 e SMA50", above),
            ("MACD sopra la linea segnale", hist > 0),
            ("ATR > 2%", atr_pct > 2),
        ],
        "reversal": [
            ("Volume medio > 1M", avgvol > 1e6),
            ("Settimana sotto -5%", week < -5),
            ("RSI 25-40", 25 <= r[-1] <= 40),
            ("Volume relativo > 1,2", rvol > 1.2),
            ("Prezzo sotto SMA20 o in recupero", c[-1] <= s20 or c[-2] <= scanner.sma(c[:-1], 20)),
            ("Istogramma MACD in miglioramento", hist > hist_prev),
            ("ATR tra 2% e 6%", 2 <= atr_pct <= 6),
        ],
        "catalyst": [
            (f"Notizia catalizzatrice nelle ultime {NEWS_HOURS} ore", bool(cat_news)),
            ("Volume superiore alla media (RVOL > 1)", rvol > 1.0),
            ("Reazione del prezzo coerente con la notizia", coherent),
            ("Volume medio > 1M", avgvol > 1e6),
        ],
    }
    # criteri di ordinamento a parita' di filtri superati (non sono probabilita' di guadagno)
    tiebreak = {
        "breakout": min(rvol, 4) * 3 - abs(dist_high) * 2,
        "momentum": min(rvol, 4) * 3 + min(max(week, 0), 10),
        "reversal": min(rvol, 4) * 3 + max(0, r[-1] - r[-2]),
        "catalyst": min(rvol, 4) * 3 + min(abs(news_score), 6) * 2,
    }
    out = {}
    for key, items in checks.items():
        passed = sum(bool(ok) for _, ok in items)
        entry = base if key == "catalyst" else {k: x for k, x in base.items() if k != "news"}
        out[key] = {**entry, "passed": passed, "total": len(items), "qualified": passed == len(items),
                    "score": round(passed / len(items) * 100 + tiebreak[key], 1),
                    "checks": [{"name": label, "ok": bool(ok)} for label, ok in items]}
    return out


def main():
    try:
        with open(DEST, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    session = session_info()
    try:
        cfg = scanner.load_config()
    except Exception as ex:  # config mancante: niente stima dei costi, il resto funziona
        print(f"config.json non leggibile ({ex}): costi non stimati", file=sys.stderr)
        cfg = None
    etoro = load_etoro()
    symbols = list(dict.fromkeys(scanner.UNIVERSE))
    t0 = time.time()
    data = scanner.fetch_many(symbols, workers=6, rng="1y")
    bench = clean_bars(scanner.fetch("QQQ", rng="1y", retries=3))
    if not bench or len(bench) < 210:
        print("QQQ non disponibile: dati precedenti conservati", file=sys.stderr)
        return 1
    date = bench[-1]["d"]
    bench_by_date = {b["d"]: b["c"] for b in bench}
    prev = state.get("screeners") or {}
    last_news = prev.get("news_fetched")
    refresh_news = os.environ.get("SKIP_LIVE_NEWS") != "1" and (not last_news or time.time() - last_news > NEWS_REFRESH_S)
    previous_news = None if refresh_news else {s: st["news"] for s, st in (prev.get("stocks") or {}).items() if st.get("news")}
    news, live_news = news_by_symbol(symbols, fetch_live=refresh_news, previous=previous_news)
    news_fetched = time.time() if refresh_news and live_news else last_news
    rankings = {key: [] for key in NAMES}
    discarded = []
    valid_bars = {}
    for sym in symbols:
        bars = clean_bars(data.get(sym))
        error = scanner.validate_bars(bars, date) if bars else "download non riuscito"
        if error:
            discarded.append({"symbol": sym, "reason": error})
            continue
        try:
            result = evaluate(sym, bars, bench_by_date, news.get(sym, []), session, cfg)
        except (ValueError, ZeroDivisionError, TypeError, IndexError, KeyError) as ex:
            discarded.append({"symbol": sym, "reason": f"errore di calcolo: {ex}"})
            continue
        if result:
            valid_bars[sym] = bars
            for key in NAMES:
                row = result[key]
                if etoro:
                    row["etoro"] = etoro.get(sym)       # None = non in elenco: da verificare
                rankings[key].append(row)
    if sum(len(v) for v in rankings.values()) == 0:
        print("Nessun titolo valido: dati precedenti conservati", file=sys.stderr)
        return 1
    check_names = {}
    for key in NAMES:
        rankings[key].sort(key=lambda x: (x["qualified"], x["passed"], x["score"]), reverse=True)
        # file piu' leggero: i nomi dei filtri una volta sola, per ogni titolo solo 1/0
        if rankings[key]:
            check_names[key] = [c["name"] for c in rankings[key][0]["checks"]]
    # candidati per il live: prime 5 di ogni lista + qualificati + a un filtro dai requisiti
    cand = []
    for key in NAMES:
        for i, row in enumerate(rankings[key]):
            if i < 5 or row["passed"] >= row["total"] - 1:
                cand.append((row["qualified"], row["passed"], row["score"], row["symbol"]))
    cand.sort(reverse=True)
    live = {}
    for *_, sym in cand:
        if len(live) >= LIVE_MAX:
            break
        if sym not in live:
            st = live_state(valid_bars[sym], session)
            if st:
                live[sym] = st
    # file piu' leggero: i dati del titolo una volta sola in "stocks", nelle liste solo l'esito
    stocks = {}
    per_list = ("passed", "total", "qualified", "score", "checks")
    for key in NAMES:
        slim = []
        for row in rankings[key]:
            sym = row["symbol"]
            base = stocks.setdefault(sym, {})
            for k2, v2 in row.items():
                if k2 not in per_list and k2 != "news":
                    base[k2] = v2
            if row.get("news"):
                base["news"] = row["news"]
            slim.append({"symbol": sym, "passed": row["passed"], "total": row["total"],
                         "qualified": row["qualified"], "score": row["score"],
                         "ok": [1 if c["ok"] else 0 for c in row["checks"]]})
        rankings[key] = slim
    state["screeners"] = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "market_date": date, "session_open": session["open"],
        "volume_share": round(session["volume_share"], 3),
        "names": NAMES, "parameters": PARAMS, "universe_size": len(symbols),
        "valid": len(symbols) - len(discarded), "news_items_live": live_news,
        "lists": rankings, "stocks": stocks, "top_limit": 5, "check_names": check_names,
        "etoro_list": bool(etoro), "live": live, "news_fetched": news_fetched,
        "trade_plan": {"target_atr": TARGET_ATR, "stop_atr": STOP_ATR, "hold_days": 5},
        "note": "Classifiche di ricerca: nessun ordine o segnale di acquisto automatico.",
    }
    state["quality"] = discarded
    with open(DEST, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Screener aggiornati ({date}, seduta {'aperta' if session['open'] else 'chiusa'}): "
          f"{state['screeners']['valid']} titoli validi, {len(live)} candidati live, "
          + (f"{live_news} notizie scaricate, " if refresh_news else "notizie della scansione precedente riusate, ") +
          f"{time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
