#!/usr/bin/env python3
"""Scanner di segnali sul Nasdaq-100 con DUE strategie indipendenti.

  BREAKOUT  swing di qualche settimana. Rottura del massimo a 20 giorni, con una
            serie di filtri pensati per scartare i falsi breakout (chiusura forte,
            volumi, base ordinata, forza relativa, no inseguimento) e con una
            conferma all'apertura del giorno dopo: se il titolo rientra sotto il
            livello rotto, il segnale viene annullato.
  RIMBALZO  swing brevissimo (massimo una settimana). Titolo in trend di fondo
            rialzista che ha avuto un ipervenduto (RSI basso) e sta risalendo,
            con incrocio rialzista del MACD, piu' conferme (Bollinger, stocastico,
            candela di rimbalzo, volumi).

- Dati giornalieri da Yahoo Finance (nessuna chiave API).
- Profitto NETTO stimato (costi eToro + tasse italiane 26%).
- Notifiche ntfy.sh con titolo [BREAKOUT] o [RIMBALZO].
- Ogni segnale e' registrato e ne viene verificato l'esito: i dati alimentano la dashboard.

Solo libreria standard: serve soltanto Python 3.9+.
"""
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime, timezone

import tradestats

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE, "config.json")
DATA_FILE = os.path.join(BASE, "docs", "data.json")

# Componenti del Nasdaq-100 (da verificare ogni dicembre: l'indice cambia ogni anno)
NASDAQ_100 = (
    "AAPL MSFT NVDA AMZN META GOOGL GOOG AVGO TSLA COST NFLX TMUS ASML CSCO AZN "
    "LIN PEP ADBE AMD TXN QCOM ISRG INTU AMGN BKNG AMAT HON CMCSA PDD ARM VRTX "
    "PANW ADP SBUX GILD MU ADI LRCX MELI INTC KLAC CRWD CEG REGN SNPS CDNS MDLZ "
    "PYPL MAR CTAS ORLY ABNB MRVL CSX FTNT WDAY DASH ADSK ROP NXPI PCAR CPRT "
    "MNST AEP PAYX FANG CHTR KDP ROST FAST ODFL KHC EA VRSK CTSH EXC GEHC DDOG "
    "XEL TEAM IDXX CCEP BKR CSGP MCHP ZS DXCM TTWO WBD SHOP TRI ALNY FER INSM "
    "MPWR STX WDC"
).split()

# Altri titoli liquidi (Nasdaq e NYSE): usciti dall'indice o mai entrati. Da verificare che siano disponibili su eToro.
EXTRA = (
    "MDB BIIB CDW GFS LULU ON TTD ILMN PLTR AXON MSTR APP COIN HOOD SMCI DKNG ZM "
    "OKTA ALGN ULTA EXPE TSCO NTES BIDU JD JPM BAC WFC C GS MS BLK SCHW AXP V MA "
    "COF USB PNC TFC SPGI MCO CME ICE AON MMC CB PGR TRV MET PRU AIG BRK-B UNH "
    "JNJ LLY ABBV MRK PFE TMO ABT DHR BMY CVS CI ELV HCA MDT SYK BSX ZTS BDX EW "
    "MCK WMT HD MCD NKE KO PG DIS LOW TGT TJX CMG YUM DG DLTR EL CL KMB GIS MO "
    "PM KR HLT RCL CCL LVS CAT DE BA GE LMT RTX NOC GD UPS FDX UNP NSC MMM EMR "
    "ETN ITW PH WM RSG XOM CVX COP EOG SLB OXY MPC PSX VLO KMI WMB OKE ORCL CRM "
    "IBM NOW UBER ACN NET SNOW ANET DELL HPQ APH GLW TEL FICO TWLO MSI FSLR ENPH "
    "T VZ NEE DUK SO D SRE SHW APD FCX NEM ECL NUE PLD AMT EQIX O SPG CCI F GM"
).split()

# Tutti i titoli analizzati dallo scanner
UNIVERSE = NASDAQ_100 + [t for t in EXTRA if t not in NASDAQ_100]

STRATEGIES = ("breakout", "rimbalzo")
LABELS = {"breakout": "BREAKOUT", "rimbalzo": "RIMBALZO"}
TAGS = {"breakout": "rocket", "rimbalzo": "arrows_counterclockwise"}


# ----------------------------------------------------------------- configurazione
DEFAULTS = {
    "position_eur": 1000, "tax_rate": 0.26, "fx_fee_per_side": 0.005,
    "leverage": 1,                 # 1 = azioni reali senza leva
    "cfd": False,                  # True = posizione CFD (costi notturni)
    "commission_per_side_eur": 0.9,  # eToro: 1-2 $ per apertura/chiusura su azioni reali
    "cfd_spread_pct": 0.0015,      # spread CFD azioni: 0,15% per operazione
    "cfd_markup_pct": 6.4,         # costo notturno CFD long azioni: 6,4% + benchmark annuo
    "cfd_benchmark_pct": 4.0,      # benchmark (tasso di riferimento): da verificare
    "ivafe_rate": 0.002,           # IVAFE 0,2% annuo sul valore (azioni reali)
}

STRATEGY_DEFAULTS = {
    "breakout": {
        "enabled": True,
        "max_new_signals_per_day": 3,
        "max_hold_days": 20,        # giorni di borsa (~4 settimane)
        "stop_atr": 2.0,
        "target_atr": 4.0,
        "min_net_profit_eur": 12,
        "require_market_uptrend": True,   # QQQ sopra la media a 200 giorni...
        "market_tolerance_pct": 0.02,     # ...con tolleranza: basta che sia entro il 2% sotto la SMA200
        # --- filtri classici
        "rsi_min": 48, "rsi_max": 72,
        "min_vol_ratio": 1.3,       # volume del giorno / media 20 giorni (prima 1,4)
        "sma50_slope_tol": 0.002,   # SMA50 in salita o al massimo piatta (-0,2% in 10 giorni)
        # --- filtri anti falso breakout
        "break_margin_atr": 0.05,   # la CHIUSURA deve stare oltre il massimo di almeno 0,05 ATR
        "max_extension_atr": 1.8,   # ...ma non oltre 1,8 ATR (non inseguire un titolo gia' partito)
        "min_close_position": 0.65, # chiusura nel 35% alto della candela (niente ombre di rifiuto)
        "max_bar_range_atr": 2.8,   # candela climax troppo larga = esaurimento
        "max_signal_gap_atr": 1.5,  # gap d'apertura del giorno del segnale (notizie/earnings)
        "max_base_depth_atr": 8.0,  # base dei 20 giorni ordinata (non troppo larga)
        "min_pct_of_high52": 0.88,  # prezzo entro il 12% dal massimo annuale (poca resistenza sopra)
        "require_rel_strength": True,  # non peggio del Nasdaq (QQQ) negli ultimi 60 giorni...
        "rel_strength_tol": 0.02,   # ...con 2 punti percentuali di tolleranza
        # --- conferma all'apertura del giorno dopo
        "entry_tol_atr": 0.1,       # apre sotto (livello - 0,1 ATR) -> falso breakout, si annulla
        "entry_max_gap_atr": 1.0,   # apre oltre (chiusura + 1 ATR) -> non inseguire, si annulla
        # --- uscita anticipata sul falso breakout (dopo l'acquisto)
        "fail_exit_days": 3,        # nei primi 3 giorni di borsa (0 = disattivata)...
        "fail_exit_tol_atr": 0.3,   # ...se chiude sotto il livello rotto di oltre 0,3 ATR: esci all'apertura dopo
    },
    "rimbalzo": {
        "enabled": True,
        "max_new_signals_per_day": 3,
        "max_hold_days": 5,         # giorni di borsa (= 1 settimana)
        "stop_atr": 1.5,
        "target_atr": 2.0,
        "min_net_profit_eur": 12,
        "require_market_uptrend": True,
        "market_tolerance_pct": 0.02,
        "require_above_sma200": True,   # solo ipervenduti dentro un trend di fondo rialzista
        # --- RSI: basso e che torna a salire
        "rsi_oversold": 42, "rsi_lookback": 5, "rsi_max_now": 58,
        # --- MACD: linea MACD che taglia da sotto la linea segnale
        "macd_cross_days": 3,       # 1 = oggi; 2 = oggi o ieri; 3 = negli ultimi 3 giorni
        # --- spazio per salire e protezione dai "coltelli che cadono"
        "min_room_atr": 0.2,        # il prezzo deve stare almeno 0,2 ATR sotto la media a 20 giorni (banda centrale)
        "max_pullback_pct": 0.25,   # calo dal massimo a 20 giorni non oltre il 25%
        # --- conferme aggiuntive (ne servono almeno min_confirmations su 5)
        "stoch_oversold": 38, "bb_lookback": 5,
        "bb_near_pct": 0.15,        # Bollinger: basta il minimo entro il 15% della larghezza delle bande dal bordo inferiore
        "bb_no_new_low": True,      # Bollinger: oggi non deve fare un nuovo minimo rispetto a ieri (ha smesso di scendere)
        "min_confirmations": 2,
        "rebound_close_position": 0.55,  # candela di rimbalzo: chiusura nel 45% alto (prima 40%)
        "vol_confirm_ratio": 0.9,   # volumi almeno al 90% della media (prima 100%)
        # --- conferma all'apertura del giorno dopo
        "entry_min_atr": 0.5,       # apre oltre 0,5 ATR sotto la chiusura -> rimbalzo fallito, annulla
        "entry_max_gap_atr": 1.0,   # apre oltre (chiusura + 1 ATR) -> rimbalzo gia' fatto, annulla
    },
}
BACKTEST_DEFAULTS = {
    "enabled": True,
    "history": "2y",          # storico scaricato nella scansione serale (circa 290 sedute testabili)
    "min_trades": 30,         # operazioni simulate minime perche' il verdetto sulla strategia sia affidabile
    "min_avg_net_eur": 0.0,   # netto medio per operazione simulata che la strategia deve superare
    "min_profit_factor": 1.0, # profit factor minimo della strategia nel backtest
    "min_ticker_trades": 3,   # sotto questa soglia lo storico del singolo titolo non pesa sul verdetto
}

LEGACY_BREAKOUT_KEYS = ("max_new_signals_per_day", "max_hold_days", "stop_atr",
                        "target_atr", "min_net_profit_eur")


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as f:
        raw = json.load(f)
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if k not in STRATEGY_DEFAULTS and k != "backtest"}}
    legacy = {k: raw[k] for k in LEGACY_BREAKOUT_KEYS if k in raw}  # vecchio config.json piatto
    for name in STRATEGIES:
        extra = legacy if name == "breakout" else {}
        cfg[name] = {**STRATEGY_DEFAULTS[name], **extra, **raw.get(name, {})}
    cfg["backtest"] = {**BACKTEST_DEFAULTS, **raw.get("backtest", {})}
    if os.environ.get("NTFY_TOPIC"):  # su GitHub il topic sta nei Secrets, non nel repo
        cfg["ntfy_topic"] = os.environ["NTFY_TOPIC"]
    return cfg


def load_state():
    state = {"updated": None, "pending": [], "open": [], "closed": [], "cancelled": []}
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, encoding="utf-8") as f:
            state.update(json.load(f))
    for key in ("pending", "open", "closed", "cancelled"):
        state.setdefault(key, [])
    return state


def save_state(state):
    state["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


def strat_of(sig):
    return sig.get("strategy") or "breakout"   # i segnali vecchi erano tutti breakout


def fetch(symbol, rng="1y", retries=2):
    """Ritorna lista di barre giornaliere [{d,o,h,l,c,v}] o None (con nuovi tentativi)."""
    for k in range(retries + 1):
        bars = _fetch_once(symbol, rng, quiet=k < retries)
        if bars:
            return bars
        if k < retries:
            time.sleep(1.0 + k)
    return None


def fetch_many(symbols, workers=6, rng="1y"):
    """Scarica piu' titoli in parallelo (circa 5-8 volte piu' veloce del ciclo sequenziale)."""
    symbols = sorted(symbols)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return dict(zip(symbols, ex.map(lambda s: fetch(s, rng), symbols)))


def _fetch_once(symbol, rng, quiet=False):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={rng}&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.load(r)["chart"]["result"][0]
        q = res["indicators"]["quote"][0]
        bars = []
        for i, ts in enumerate(res["timestamp"]):
            o, h, l, c, v = (q["open"][i], q["high"][i], q["low"][i],
                             q["close"][i], q["volume"][i])
            if None in (o, h, l, c, v):
                continue
            bars.append({"d": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d"),
                         "o": o, "h": h, "l": l, "c": c, "v": v})
        return bars
    except Exception as e:  # rete assente, simbolo errato, ecc.
        if not quiet:
            print(f"  ! {symbol}: {e}", file=sys.stderr)
        return None


# ----------------------------------------------------------------- indicatori
def sma(vals, n):
    return sum(vals[-n:]) / n


def sma_series(vals, n):
    """Media mobile semplice su tutta la serie (None dove non calcolabile)."""
    out = []
    for i in range(len(vals)):
        w = vals[max(0, i - n + 1):i + 1]
        out.append(sum(w) / n if i >= n - 1 and None not in w else None)
    return out


def ema_series(vals, n):
    k = 2.0 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def _rsi_from(avg_gain, avg_loss):
    return 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)


def rsi_series(closes, n=14):
    """RSI di Wilder (lo stesso di eToro/TradingView). None nelle prime n barre."""
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    out[n] = _rsi_from(ag, al)
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = _rsi_from(ag, al)
    return out


def macd_series(closes, fast=12, slow=26, signal=9):
    """Ritorna (linea MACD, linea segnale)."""
    ef, es = ema_series(closes, fast), ema_series(closes, slow)
    macd = [a - b for a, b in zip(ef, es)]
    return macd, ema_series(macd, signal)


def bollinger_at(closes, idx, n=20, k=2.0):
    """Bande di Bollinger alla barra idx (indice positivo): (centrale, alta, bassa)."""
    w = closes[idx - n + 1:idx + 1]
    mid = sum(w) / n
    sd = (sum((x - mid) ** 2 for x in w) / n) ** 0.5
    return mid, mid + k * sd, mid - k * sd


def stochastic(bars, n=14, k_smooth=3, d_smooth=3):
    """Stocastico lento (14,3,3): ritorna (%K, %D)."""
    raw = []
    for i in range(len(bars)):
        if i < n - 1:
            raw.append(None)
            continue
        w = bars[i - n + 1:i + 1]
        hh, ll = max(b["h"] for b in w), min(b["l"] for b in w)
        raw.append(50.0 if hh == ll else 100 * (bars[i]["c"] - ll) / (hh - ll))
    k = sma_series(raw, k_smooth)
    return k, sma_series(k, d_smooth)


def atr(bars, n=14):
    trs = []
    for i in range(-n, 0):
        b, prev = bars[i], bars[i - 1]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - prev["c"]), abs(b["l"] - prev["c"])))
    return sum(trs) / n


_CACHE = {}


def cached(kind, bars, fn):
    """Calcola un indicatore una sola volta per serie di barre (condiviso tra le strategie)."""
    key = (kind, id(bars), len(bars))
    if key not in _CACHE:
        _CACHE[key] = fn()
    return _CACHE[key]


def close_position(b):
    """Dove chiude la candela nel suo range: 0 = sul minimo, 1 = sul massimo."""
    rng = b["h"] - b["l"]
    return (b["c"] - b["l"]) / rng if rng > 0 else 0.5


# ------------------------------------------------------------ costi e tasse
def est_days(p):
    """Giorni di calendario di detenzione usati nelle stime (caso peggiore: scadenza)."""
    return int(p.get("est_hold_days", round(p["max_hold_days"] * 7 / 5)))


def net_result(entry, exit_, cfg, days=0):
    """Risultato netto in EUR su una posizione di cfg['position_eur'].

    days = giorni di calendario in cui la posizione resta aperta.
    Costi inclusi:
      - conversione EUR/USD eToro (fx_fee_per_side) in apertura e in chiusura;
      - azioni reali senza leva: commissione per lato e IVAFE 0,2% annuo
        (nessun costo notturno);
      - CFD o leva > 1: spread 0,15% per lato e costo notturno
        (6,4% + benchmark) / 365 per ogni giorno, sul valore dell'esposizione.
    Tasse: 26% sulla plusvalenza; in perdita non si paga nulla
    (la minusvalenza resta compensabile per 4 anni).
    """
    pos = cfg["position_eur"]
    lev = cfg["leverage"]
    cfd = bool(cfg["cfd"]) or lev > 1
    exposure = pos * lev
    ret = exit_ / entry - 1
    gross = exposure * ret
    fx = cfg["fx_fee_per_side"]
    costs = pos * fx + max(pos + gross, 0) * fx
    if cfd:
        costs += exposure * cfg["cfd_spread_pct"] * 2
        costs += exposure * (cfg["cfd_markup_pct"] + cfg["cfd_benchmark_pct"]) / 100 / 365 * days
    else:
        costs += cfg["commission_per_side_eur"] * 2
        costs += exposure * (1 + ret) * cfg["ivafe_rate"] * days / 365
    pre_tax = gross - costs
    tax = max(pre_tax, 0) * cfg["tax_rate"]
    return {"gross": round(gross, 2), "fees": round(costs, 2),
            "tax": round(tax, 2), "pre_tax": round(pre_tax, 2),
            "net": round(pre_tax - tax, 2)}


# ------------------------------------------------------------- segnali
def _first_failed(checks):
    for name, ok in checks:
        if not ok:
            return name
    return None


def _build_signal(strategy, symbol, last, c, a, p, cfg, **extra):
    target = c + p["target_atr"] * a
    stop = c - p["stop_atr"] * a
    d = est_days(p)
    est = net_result(c, target, cfg, d)
    loss = net_result(c, stop, cfg, d)
    sig = {"strategy": strategy, "symbol": symbol, "signal_date": last["d"],
           "ref_price": round(c, 2), "atr": round(a, 4),
           "target": round(target, 2), "stop": round(stop, 2),
           "est_profit_net": est["net"], "est_loss_net": loss["net"]}
    sig.update(extra)
    return sig, est["net"]


def analyze_breakout(symbol, bars, cfg, bench):
    """Breakout del massimo a 20 giorni. Ritorna (segnale|None, filtro che ha scartato)."""
    p = cfg["breakout"]
    if not bars or len(bars) < 210:
        return None, "dati insufficienti"
    closes = [b["c"] for b in bars]
    vols = [b["v"] for b in bars]
    last, prev = bars[-1], bars[-2]
    c = last["c"]
    s50, s200 = sma(closes, 50), sma(closes, 200)
    s50_10d_ago = sum(closes[-60:-10]) / 50
    r = cached("rsi", bars, lambda: rsi_series(closes))[-1]
    base = bars[-21:-1]
    level = max(b["h"] for b in base)             # massimo dei 20 giorni PRIMA di oggi
    base_low = min(b["l"] for b in base)
    high52 = max(b["h"] for b in bars)
    a = cached("atr", bars, lambda: atr(bars))
    vol_ratio = last["v"] / sma(vols[:-1], 20)
    cpos = close_position(last)
    rng = last["h"] - last["l"]
    gap = last["o"] - prev["c"]

    rel = None
    if bench and len(bench) > 61 and len(closes) > 61:
        rel = (c / closes[-61] - 1) - (bench[-1] / bench[-61] - 1)

    checks = [
        ("trend", c > s50 > s200 and s50 >= s50_10d_ago * (1 - p["sma50_slope_tol"])),
        ("breakout (chiusura oltre il massimo)", c >= level + p["break_margin_atr"] * a),
        ("non inseguire (gia' esteso)", c - level <= p["max_extension_atr"] * a),
        ("chiusura forte", c > last["o"] and cpos >= p["min_close_position"]),
        ("volumi", vol_ratio >= p["min_vol_ratio"]),
        ("RSI", p["rsi_min"] <= r <= p["rsi_max"]),
        ("candela climax", rng <= p["max_bar_range_atr"] * a),
        ("gap da notizie", gap <= p["max_signal_gap_atr"] * a),
        ("base ordinata", (level - base_low) <= p["max_base_depth_atr"] * a),
        ("vicino ai massimi annuali", c >= p["min_pct_of_high52"] * high52),
        ("forza relativa", (not p["require_rel_strength"]) or rel is None or rel > -p["rel_strength_tol"]),
    ]
    failed = _first_failed(checks)
    if failed:
        return None, failed

    score = (vol_ratio + cpos + (c / s50 - 1) * 5 + (rel or 0) * 5
             + (70 - abs(r - 60)) / 20)
    why = [f"chiusura {c:.2f} sopra il massimo a 20 gg ({level:.2f})",
           f"volumi x{vol_ratio:.1f}", f"chiusura a {cpos * 100:.0f}% della candela"]
    if rel is not None:
        why.append(f"vs QQQ {rel * 100:+.1f}% (60 gg)")
    sig, net = _build_signal(
        "breakout", symbol, last, c, a, p, cfg,
        rsi=round(r, 1), vol_ratio=round(vol_ratio, 2), level=round(level, 2),
        entry_min=round(level - p["entry_tol_atr"] * a, 2),
        entry_max=round(c + p["entry_max_gap_atr"] * a, 2),
        score=round(score, 2), why=why)
    if net < p["min_net_profit_eur"]:
        return None, "profitto netto minimo"
    return sig, None


def analyze_rimbalzo(symbol, bars, cfg, bench):
    """Rimbalzo da ipervenduto (orizzonte max 1 settimana)."""
    p = cfg["rimbalzo"]
    if not bars or len(bars) < 210:
        return None, "dati insufficienti"
    n = len(bars)
    closes = [b["c"] for b in bars]
    vols = [b["v"] for b in bars]
    last = bars[-1]
    c = last["c"]
    a = cached("atr", bars, lambda: atr(bars))
    s200 = sma(closes, 200)
    vol_ratio = last["v"] / sma(vols[:-1], 20)
    cpos = close_position(last)

    # RSI: e' stato basso di recente e adesso risale
    r_s = cached("rsi", bars, lambda: rsi_series(closes))
    r, r_prev = r_s[-1], r_s[-2]
    r_low = min(r_s[-p["rsi_lookback"]:])

    # filtri economici prima: evitano di calcolare MACD/stocastico sulla gran parte dei titoli
    for name, ok in (("trend di fondo (sopra SMA200)", (not p["require_above_sma200"]) or c > s200),
                     ("RSI ipervenduto", r_low <= p["rsi_oversold"]),
                     ("RSI che risale", r > r_prev and r <= p["rsi_max_now"])):
        if not ok:
            return None, name

    # MACD: la linea MACD taglia la linea segnale DAL BASSO verso l'alto
    macd, msig = macd_series(closes)
    cross_idx = None
    for k in range(1, p["macd_cross_days"] + 1):
        i = n - k
        if macd[i - 1] <= msig[i - 1] and macd[i] > msig[i]:
            cross_idx = i
            break
    macd_ok = cross_idx is not None and macd[-1] > msig[-1]

    # spazio verso la media a 20 giorni e calo dal massimo recente
    mid = bollinger_at(closes, n - 1)[0]
    high20 = max(b["h"] for b in bars[-20:])
    pullback = (high20 - c) / high20

    checks = [
        ("trend di fondo (sopra SMA200)", (not p["require_above_sma200"]) or c > s200),
        ("RSI ipervenduto", r_low <= p["rsi_oversold"]),
        ("RSI che risale", r > r_prev and r <= p["rsi_max_now"]),
        ("incrocio MACD", macd_ok),
        ("spazio verso la media", mid - c >= p["min_room_atr"] * a),
        ("calo eccessivo", pullback <= p["max_pullback_pct"]),
    ]
    failed = _first_failed(checks)
    if failed:
        return None, failed

    # conferme aggiuntive
    conf = []
    def near_lower(j):
        _, up_j, low_j = bollinger_at(closes, n - j)
        return bars[n - j]["l"] <= low_j + p["bb_near_pct"] * (up_j - low_j)
    touched = any(near_lower(j) for j in range(1, p["bb_lookback"] + 1))
    prev = bars[-2]
    stopped_falling = (not p["bb_no_new_low"]) or last["l"] >= prev["l"]
    if touched and c > prev["c"] and stopped_falling:
        conf.append("Bollinger: vicino/sotto la banda inferiore, ha smesso di scendere e risale")
    k_s, d_s = stochastic(bars)
    st_cross = any(k_s[n - j] > d_s[n - j] and k_s[n - j - 1] <= d_s[n - j - 1]
                   for j in (1, 2))
    if st_cross and min(k_s[-3:]) <= p["stoch_oversold"]:
        conf.append("stocastico: incrocio rialzista da ipervenduto")
    if c > last["o"] and cpos >= p["rebound_close_position"]:
        conf.append("candela di rimbalzo (chiude verde in alto)")
    if vol_ratio >= p["vol_confirm_ratio"]:
        conf.append(f"volumi nella media o sopra (x{vol_ratio:.1f})")
    if macd[cross_idx] < 0:
        conf.append("MACD incrocia sotto lo zero (pullback profondo)")
    if len(conf) < p["min_confirmations"]:
        return None, "conferme insufficienti"

    score = (len(conf) + (p["rsi_oversold"] - r_low) / 10
             + (mid - c) / a * 0.3 + min(vol_ratio, 3) * 0.3)
    why = [f"RSI {r_low:.0f} -> {r:.0f}", "MACD incrocia al rialzo il segnale"] + conf
    sig, net = _build_signal(
        "rimbalzo", symbol, last, c, a, p, cfg,
        rsi=round(r, 1), rsi_low=round(r_low, 1), vol_ratio=round(vol_ratio, 2),
        level=round(mid, 2), confirmations=len(conf),
        entry_min=round(c - p["entry_min_atr"] * a, 2),
        entry_max=round(c + p["entry_max_gap_atr"] * a, 2),
        score=round(score, 2), why=why)
    if net < p["min_net_profit_eur"]:
        return None, "profitto netto minimo"
    return sig, None


ANALYZERS = {"breakout": analyze_breakout, "rimbalzo": analyze_rimbalzo}


def market_gap(bench):
    """Distanza di QQQ dalla sua SMA200 (es. -0.015 = 1,5% sotto). None se mancano i dati."""
    if not bench or len(bench) < 200:
        return None
    closes = [b["c"] for b in bench]
    return closes[-1] / sma(closes, 200) - 1


def market_ok(bench, tol=0.0):
    g = market_gap(bench)
    return g is not None and g > -tol


# ------------------------------------------------------ tracciamento esiti
def activate_pending(state, data, cfg):
    """Il segnale diventa operazione alla prima barra successiva (ingresso = apertura),
    purche' l'apertura confermi il segnale: altrimenti viene annullato.
    Ritorna la lista dei segnali annullati."""
    still, cancelled = [], []
    for sig in state["pending"]:
        bars = data.get(sig["symbol"]) or []
        nxt = next((b for b in bars if b["d"] > sig["signal_date"]), None)
        if not nxt:
            still.append(sig)
            continue
        entry = nxt["o"]
        lo, hi = sig.get("entry_min"), sig.get("entry_max")
        code = None
        if lo is not None and entry < lo:
            code = "sotto_livello"      # breakout: rientrato nel range; rimbalzo: apertura debole
        elif hi is not None and entry > hi:
            code = "gap_alto"           # troppo lontano dal segnale: sarebbe inseguire
        if code:
            sig.update(cancel_date=nxt["d"], open=round(entry, 2), cancel_reason=code)
            state["cancelled"].append(sig)
            cancelled.append(sig)
            continue
        p = cfg[strat_of(sig)]
        sig.update(entry_date=nxt["d"], entry=round(entry, 2),
                   stop=round(entry - p["stop_atr"] * sig["atr"], 2),
                   target=round(entry + p["target_atr"] * sig["atr"], 2))
        state["open"].append(sig)
    state["pending"] = still
    state["cancelled"] = state["cancelled"][-60:]
    return cancelled


def update_open(state, data, cfg, warn=None, intraday=False):
    """Chiude le operazioni che hanno toccato stop, target o scadenza.

    Breakout: se nei primi `fail_exit_days` giorni una candela chiude sotto il livello rotto
    (di oltre `fail_exit_tol_atr` ATR) il breakout e' fallito: si esce all'apertura della
    seduta successiva (reason 'falso_breakout'). Se quella seduta non c'e' ancora, l'operazione
    resta aperta e il segnale viene aggiunto a `warn` (una sola volta) per avvisare di uscire.

    intraday=True: l'ultima candela e' ancora in formazione, quindi si controllano solo stop e
    obiettivo (minimo e massimo toccati finora); scadenza e falso breakout aspettano la chiusura.
    """
    notes, still = [], []
    for sig in state["open"]:
        p = cfg[strat_of(sig)]
        max_hold = p["max_hold_days"]
        fail_days = p.get("fail_exit_days", 0) if strat_of(sig) == "breakout" else 0
        fail_level = (sig["level"] - p.get("fail_exit_tol_atr", 0) * sig["atr"]) if sig.get("level") else None
        bars = [b for b in (data.get(sig["symbol"]) or []) if b["d"] >= sig["entry_date"]]
        exit_price = reason = exit_date = exit_bar = None
        failed_tonight = False
        for i, b in enumerate(bars):
            if b["o"] <= sig["stop"] or b["l"] <= sig["stop"]:
                exit_price, reason = min(b["o"], sig["stop"]), "stop"
            elif b["o"] >= sig["target"] or b["h"] >= sig["target"]:
                exit_price, reason = max(b["o"], sig["target"]), "target"
            elif (not intraday) and fail_days and fail_level is not None and i < fail_days and b["c"] < fail_level:
                if i + 1 < len(bars):
                    exit_bar = bars[i + 1]
                    exit_price, reason = exit_bar["o"], "falso_breakout"
                else:
                    failed_tonight = True       # ha appena chiuso sotto il livello: si esce domani
                    break
            elif (not intraday) and i + 1 >= max_hold:
                exit_price, reason = b["c"], "scadenza"
            if reason:
                exit_date = (exit_bar or b)["d"]
                break
        if failed_tonight and not sig.get("fail_alerted"):
            sig["fail_alerted"] = True
            if warn is not None:
                warn.append((sig, bars[-1]["c"]))
        if reason:
            held = (datetime.strptime(exit_date, "%Y-%m-%d")
                    - datetime.strptime(sig["entry_date"], "%Y-%m-%d")).days
            res = net_result(sig["entry"], exit_price, cfg, held)
            sig.update(exit_date=exit_date, exit=round(exit_price, 2), reason=reason,
                       result_net=res["net"], tax=res["tax"], fees=res["fees"], days_held=held)
            state["closed"].append(sig)
            notes.append(sig)
        else:
            if bars:
                sig["last_price"] = round(bars[-1]["c"], 2)
                sig["bars_held"] = len(bars)
            still.append(sig)
    state["open"] = still
    return notes


# ------------------------------------------------------------- backtest
def _bench_index(bench):
    """Per ogni data di QQQ: (indice, distanza dalla SMA200) per filtrare il mercato nel passato."""
    if not bench:
        return {}
    closes = [b["c"] for b in bench]
    s200 = sma_series(closes, 200)
    return {b["d"]: (i, (closes[i] / s200[i] - 1) if s200[i] else None) for i, b in enumerate(bench)}


def backtest_symbol(name, sym, bars, cfg, bench, bidx):
    """Rifa' girare la strategia giorno per giorno sullo storico di un titolo (senza guardare il futuro)
    e simula ogni segnale con le stesse regole dal vivo: conferma all'apertura, stop, obiettivo,
    scadenza, uscita sul falso breakout, costi e tasse. Ritorna la lista delle operazioni chiuse."""
    p = cfg[name]
    trades, i, n = [], 210, len(bars) if bars else 0
    bench_closes = [b["c"] for b in bench] if bench else None
    while i < n - 1:
        day = bars[i]["d"]
        bi = bidx.get(day)
        if p["require_market_uptrend"]:
            if not bi or bi[1] is None or bi[1] <= -p.get("market_tolerance_pct", 0):
                i += 1
                continue
        hist = bars[:i + 1]
        bc = bench_closes[:bi[0] + 1] if (bench_closes and bi) else None
        _CACHE.clear()                      # le fette sono oggetti nuovi: niente cache tra un giorno e l'altro
        sig, _ = ANALYZERS[name](sym, hist, cfg, bc)
        if not sig:
            i += 1
            continue
        st = {"pending": [sig], "open": [], "closed": [], "cancelled": []}
        future = {sym: bars}
        activate_pending(st, future, cfg)
        if st["open"]:
            update_open(st, future, cfg)
        if st["closed"]:
            t = st["closed"][0]
            trades.append({"symbol": sym, "entry_date": t["entry_date"], "exit_date": t["exit_date"],
                           "result_net": t["result_net"], "reason": t["reason"]})
            # niente nuovo segnale sullo stesso titolo finche' l'operazione e' aperta (come dal vivo)
            i = next((k for k in range(i, n) if bars[k]["d"] > t["exit_date"]), n)
        elif st["open"]:
            break                           # operazione ancora aperta a fine storico: non conteggiata
        else:
            i += 1                          # annullato all'apertura
    _CACHE.clear()
    return trades


def run_backtest(data, cfg, bench):
    """Backtest di entrambe le strategie su tutto l'universo. Ritorna {strategia: [operazioni]}."""
    bidx = _bench_index(bench)
    out = {}
    for name in STRATEGIES:
        if not cfg[name]["enabled"]:
            continue
        t0, trades = time.time(), []
        for sym in UNIVERSE:
            if data.get(sym):
                trades += backtest_symbol(name, sym, data[sym], cfg, bench, bidx)
        out[name] = trades
        print(f"[BACKTEST {LABELS[name]}] {len(trades)} operazioni simulate in {time.time() - t0:.0f}s")
    return out


def _brief(stats):
    keys = ("n", "win", "avg", "pf", "mdd", "verdict")
    return {k: stats.get(k) for k in keys}


def backtest_verdict(sig, bt_trades, cfg):
    """Verdetto del backtest su un segnale: 'confermato' o 'non confermato', con le motivazioni.
    Confermato = la strategia e' in attivo sullo storico (campione sufficiente, netto medio e profit
    factor sopra soglia) E, se il titolo ha abbastanza precedenti, anche sul titolo e' in attivo."""
    b = cfg["backtest"]
    all_t = bt_trades.get(strat_of(sig)) or []
    tick_t = [t for t in all_t if t["symbol"] == sig["symbol"]]
    s, t = tradestats.summarize(all_t), tradestats.summarize(tick_t)
    reasons, ok = [], True
    if s["n"] < b["min_trades"]:
        ok = False
        reasons.append(f"strategia: solo {s['n']} operazioni simulate (ne servono {b['min_trades']})")
    else:
        pf = s.get("pf")
        if s["avg"] <= b["min_avg_net_eur"]:
            ok = False
            reasons.append(f"strategia: netto medio {s['avg']:+.0f} EUR su {s['n']} operazioni")
        elif pf is not None and pf < b["min_profit_factor"]:
            ok = False
            reasons.append(f"strategia: profit factor {pf}")
        else:
            reasons.append(f"strategia: {s['n']} op., vittorie {s['win']:.0f}%, netto medio {s['avg']:+.0f} EUR"
                           + (f", PF {pf}" if pf is not None else ""))
    if t["n"] >= b["min_ticker_trades"]:
        if t["avg"] <= 0:
            ok = False
        reasons.append(f"{sig['symbol']}: {t['n']} op., vittorie {t['win']:.0f}%, netto medio {t['avg']:+.0f} EUR")
    else:
        reasons.append(f"{sig['symbol']}: {t['n']} precedenti, troppo pochi per giudicare il titolo")
    return {"verdict": "confermato" if ok else "non confermato", "why": reasons,
            "strategy": _brief(s), "ticker": _brief(t)}


# ---------------------------------------------------------- notifiche
def notify(cfg, title, message, priority="default", tags=None):
    topic = cfg.get("ntfy_topic")
    if not topic:
        return
    headers = {"Title": title.encode("latin-1", "replace").decode("latin-1"),
               "Priority": priority}
    if tags:
        headers["Tags"] = tags
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=message.encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        print(f"  ! notifica fallita: {e}", file=sys.stderr)


def _costs_line(cfg, p):
    kind = "interessi notturni CFD" if (cfg["cfd"] or cfg["leverage"] > 1) else "IVAFE"
    return (f"Incluso: tasse 26%, cambio, commissioni e {kind} "
            f"(stima su {est_days(p)} giorni).")


def fmt_signal(sig, cfg):
    p = cfg[strat_of(sig)]
    if strat_of(sig) == "breakout":
        head = (f"Chiusura {sig['ref_price']} $ sopra il massimo a 20 giorni "
                f"({sig['level']} $), volumi x{sig['vol_ratio']}.")
        rule = (f"Compra domani all'apertura SOLO se apre tra {sig['entry_min']} e "
                f"{sig['entry_max']} $. Sotto = falso breakout (salta); "
                f"sopra = stai inseguendo (salta).")
        horizon = f"Chiudi comunque entro {p['max_hold_days']} giorni di borsa."
    else:
        head = (f"RSI {sig['rsi_low']} -> {sig['rsi']} e MACD incrocia al rialzo il segnale. "
                f"Conferme: {sig['confirmations']}/5.")
        rule = (f"Compra domani all'apertura SOLO se apre tra {sig['entry_min']} e "
                f"{sig['entry_max']} $. Sotto = rimbalzo fallito (salta); "
                f"sopra = rimbalzo gia' fatto (salta).")
        horizon = (f"Chiudi comunque entro {p['max_hold_days']} giorni di borsa "
                   f"(max 1 settimana). Media a 20 gg ~{sig['level']} $.")
    risk = (f"Dopo l'acquisto: stop = prezzo - {p['stop_atr'] * sig['atr']:.2f} $, "
            f"obiettivo = prezzo + {p['target_atr'] * sig['atr']:.2f} $ (ATR {sig['atr']:.2f}).")
    bt = sig.get("backtest")
    btline = ""
    if bt:
        btline = (f"BACKTEST: {bt['verdict'].upper()} - " + "; ".join(bt["why"]) + "\n")
    return (f"{btline}{head}\n{rule}\n"
            f"Obiettivo ~{sig['target']} $ -> profitto stimato NETTO "
            f"{sig['est_profit_net']:+.0f} EUR su {cfg['position_eur']} EUR\n"
            f"Stop-loss ~{sig['stop']} $ (perdita {sig['est_loss_net']:+.0f} EUR)\n"
            f"{risk}\n{horizon}\n{_costs_line(cfg, p)}")


# ---------------------------------------------------------------- qualita' dei dati
def validate_bars(bars, last_date):
    """Controlli di qualita' sui dati scaricati. Ritorna il motivo dello scarto o None."""
    if not bars or len(bars) < 210:
        return "storico insufficiente"
    if (datetime.strptime(last_date, "%Y-%m-%d") - datetime.strptime(bars[-1]["d"], "%Y-%m-%d")).days > 5:
        return "dati non aggiornati"
    if min(b["l"] for b in bars) <= 0 or any(b["h"] < b["l"] for b in bars):
        return "prezzi incoerenti"
    if sum(b["v"] for b in bars[-20:]) == 0:
        return "volumi nulli"
    if any(abs(bars[i]["c"] / bars[i - 1]["c"] - 1) > 0.35 for i in range(1, len(bars))):
        return "salto anomalo (split o errore)"
    return None


def update_stats(state):
    state["stats"] = {n: tradestats.summarize([t for t in state["closed"] if strat_of(t) == n])
                      for n in STRATEGIES}
    state["stats"]["all"] = tradestats.summarize(state["closed"])
    # risultati reali divisi per verdetto del backtest: dicono se il verdetto e' utile
    for v in ("confermato", "non confermato"):
        state["stats"]["bt_" + v.replace(" ", "_")] = tradestats.summarize(
            [t for t in state["closed"] if (t.get("backtest") or {}).get("verdict") == v])


# ---------------------------------------------------------------- main
def run():
    cfg = load_config()
    state = load_state()
    # SCAN_MODE=monitor: controllo intraday leggero (solo operazioni aperte e in attesa).
    # I nuovi segnali si cercano solo a mercato chiuso, su candele giornaliere complete.
    monitor = os.environ.get("SCAN_MODE", "full").strip().lower() == "monitor"
    before = json.dumps(state, sort_keys=True)
    tracked = {s["symbol"] for s in state["open"] + state["pending"]}
    if monitor and not tracked:
        print("[controllo] nessuna operazione da seguire.")
        return 0
    print("Scarico dati..." if not monitor else f"Controllo intraday di {len(tracked)} titoli...")
    _CACHE.clear()
    t0 = time.time()
    data = fetch_many(tracked if monitor else set(UNIVERSE) | tracked,
                      rng="1y" if monitor else (cfg["backtest"]["history"] if cfg["backtest"]["enabled"] else "1y"))
    print(f"Scaricati {sum(1 for v in data.values() if v)}/{len(data)} titoli in {time.time() - t0:.0f}s")
    if sum(1 for v in data.values() if v) < (1 if monitor else 10):
        print("Dati insufficienti (rete?). Esco senza modificare nulla.")
        return 1
    quality, bench = state.get("quality", []), None
    if not monitor:
        bench = fetch("QQQ", cfg["backtest"]["history"] if cfg["backtest"]["enabled"] else "1y")
        last_date = bench[-1]["d"] if bench else datetime.now(timezone.utc).strftime("%Y-%m-%d")
        quality = []
        for sym in UNIVERSE:
            why = validate_bars(data.get(sym), last_date) if data.get(sym) else "download non riuscito"
            if why:
                quality.append({"symbol": sym, "reason": why})
                data[sym] = None        # scartato: non genera segnali ne' tracciamento con dati dubbi
        if quality:
            print(f"Dati scartati ({len(quality)}): " + ", ".join(f"{q['symbol']} ({q['reason']})" for q in quality[:12]))

    # 1) conferma all'apertura dei segnali di ieri
    for sig in activate_pending(state, data, cfg):
        label = LABELS[strat_of(sig)]
        why = ("ha aperto sotto il livello (falso breakout evitato)"
               if strat_of(sig) == "breakout" and sig["cancel_reason"] == "sotto_livello"
               else "apertura debole, rimbalzo non confermato"
               if sig["cancel_reason"] == "sotto_livello"
               else "gap troppo alto, non inseguire")
        print(f"Annullato {label} {sig['symbol']}: {why}")
        notify(cfg, f"[{label}] ANNULLATO {sig['symbol']}",
               f"Il segnale di ieri non e' confermato: {why} "
               f"(apertura {sig['open']} $). Non comprare.", "low", TAGS[strat_of(sig)])

    # 2) esiti delle operazioni aperte
    warn = []
    for sig in update_open(state, data, cfg, warn, intraday=monitor):
        label = LABELS[strat_of(sig)]
        if sig["reason"] == "falso_breakout" and sig.get("fail_alerted"):
            continue            # avvisato ieri sera: l'uscita e' gia' stata segnalata
        icon = {"target": "obiettivo raggiunto", "stop": "stop-loss colpito",
                "scadenza": "tempo scaduto",
                "falso_breakout": "falso breakout, uscita anticipata"}[sig["reason"]]
        notify(cfg, f"[{label}] CHIUDI {sig['symbol']} - {icon}",
               f"Esito stimato netto: {sig['result_net']:+.0f} EUR "
               f"(ingresso {sig['entry']} $, uscita ~{sig['exit']} $).",
               "high", TAGS[strat_of(sig)])

    for sig, close_px in warn:
        label = LABELS[strat_of(sig)]
        print(f"[{label}] {sig['symbol']}: chiusura sotto il livello rotto, uscita domani")
        notify(cfg, f"[{label}] ESCI DOMANI {sig['symbol']} - falso breakout",
               f"Ha chiuso a {close_px:.2f} $, sotto il livello di breakout ({sig['level']} $). "
               f"Il breakout e' fallito: chiudi la posizione domani all'apertura, senza aspettare lo stop "
               f"({sig['stop']} $).", "high", TAGS[strat_of(sig)])

    if monitor:
        if json.dumps(state, sort_keys=True) != before:
            update_stats(state)
            save_state(state)
            print("Controllo intraday: stato aggiornato.")
        else:
            print("Controllo intraday: nessuna novita'.")
        return 0

    # 3) nuovi segnali, strategia per strategia
    bt_trades = {}
    if cfg["backtest"]["enabled"]:
        bt_trades = run_backtest(data, cfg, bench)
        state["backtest"] = {"date": bench[-1]["d"] if bench else None,
                             "from": bench[210]["d"] if bench and len(bench) > 210 else None,
                             "rules": {k: cfg["backtest"][k] for k in ("min_trades", "min_avg_net_eur",
                                                                      "min_profit_factor", "min_ticker_trades")},
                             **{n: _brief(tradestats.summarize(t)) for n, t in bt_trades.items()}}

    busy = {s["symbol"] for s in state["open"] + state["pending"]}
    uptrend = market_ok(bench)
    gap = market_gap(bench)
    funnels = {}
    for name in STRATEGIES:
        p = cfg[name]
        if not p["enabled"]:
            funnels[name] = {"status": "disattivata"}
            continue
        if p["require_market_uptrend"] and not market_ok(bench, p.get("market_tolerance_pct", 0)):
            print(f"[{LABELS[name]}] Nasdaq oltre il {p.get('market_tolerance_pct', 0) * 100:.0f}% "
                  f"sotto la media a 200 giorni: nessun nuovo segnale.")
            funnels[name] = {"status": "mercato", "found": 0, "top": []}
            continue
        found, funnel = [], Counter()
        bench_closes = [b["c"] for b in bench] if bench else None
        for sym in UNIVERSE:
            if sym in busy:
                continue
            sig, failed = ANALYZERS[name](sym, data.get(sym), cfg, bench_closes)
            if sig:
                found.append(sig)
            else:
                funnel[failed] += 1
        found.sort(key=lambda s: s["score"], reverse=True)
        for sig in found[:p["max_new_signals_per_day"]]:
            if cfg["backtest"]["enabled"]:
                sig["backtest"] = backtest_verdict(sig, bt_trades, cfg)
                print(f"[{LABELS[name]}] {sig['symbol']}: backtest {sig['backtest']['verdict']}")
            state["pending"].append(sig)
            busy.add(sig["symbol"])
            bt_tag = f" - backtest: {sig['backtest']['verdict']}" if sig.get("backtest") else ""
            notify(cfg, f"[{LABELS[name]}] COMPRA {sig['symbol']}{bt_tag}",
                   fmt_signal(sig, cfg), "high", TAGS[name])
            print(f"[{LABELS[name]}] Segnale: {sig['symbol']}")
        if not found:
            top = ", ".join(f"{k} ({v})" for k, v in funnel.most_common(3))
            print(f"[{LABELS[name]}] Nessun segnale. Filtri piu' selettivi: {top}")
        funnels[name] = {"status": "ok", "found": len(found),
                         "top": [[k, v] for k, v in funnel.most_common(5)]}

    state["quality"] = quality
    state["funnel"] = funnels         # la dashboard mostra perche' non ci sono segnali
    if bench:
        closes = [b["c"] for b in bench]
        state["market"] = {"date": bench[-1]["d"], "close": round(closes[-1], 2),
                           "sma200": round(sma(closes, 200), 2), "ok": uptrend,
                           "gap_pct": round(gap * 100, 2) if gap is not None else None,
                           "tolerance_pct": {n: round(cfg[n].get("market_tolerance_pct", 0) * 100, 1)
                                             for n in STRATEGIES}}
    update_stats(state)

    # parametri usati dalla dashboard per il profitto netto "se chiudi ora"
    state["config"] = {k: cfg[k] for k in (
        "position_eur", "fx_fee_per_side", "tax_rate", "leverage", "cfd",
        "commission_per_side_eur", "cfd_spread_pct", "cfd_markup_pct",
        "cfd_benchmark_pct", "ivafe_rate")}
    state["config"]["est_hold_days"] = {n: est_days(cfg[n]) for n in STRATEGIES}
    state["config"]["max_hold_days"] = {n: cfg[n]["max_hold_days"] for n in STRATEGIES}
    save_state(state)
    print(f"Fatto. Aperte: {len(state['open'])}, chiuse: {len(state['closed'])}, "
          f"annullate (totale recente): {len(state['cancelled'])}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
