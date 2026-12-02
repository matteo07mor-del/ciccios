#!/usr/bin/env python3
"""Backtest dei 4 screener con le regole REALI di screeners.py, costi eToro e tasse inclusi.

Regole di simulazione (uguali per tutti gli screener):
  - segnale: titolo "qualificato" alla chiusura del giorno D (tutti i filtri superati);
  - ingresso all'apertura del giorno D+1, azioni reali senza leva, importo di config.json;
  - obiettivo +2 ATR, stop -1,5 ATR (ATR alla chiusura di D);
  - uscita al primo tra obiettivo, stop o chiusura della 5a seduta;
    se nella stessa seduta si toccano sia stop sia obiettivo si conta lo stop (prudente);
  - una sola posizione aperta per titolo e per screener;
  - costi: cambio EUR/USD, commissioni, IVAFE e tasse 26% (scanner.net_result).

News Catalyst NON e' testabile: non esiste uno storico gratuito delle notizie.
Variante in piu': Momentum con MACD anche sopra lo zero (la regola precedente), per confronto.

Uso:  python backtest_screeners.py        (3 anni)
      python backtest_screeners.py 5y
Scrive docs/backtest.json, letto dalla dashboard.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

import scanner
import screeners
import tradestats

HISTORY = sys.argv[1] if len(sys.argv) > 1 else "3y"
WINDOW = 260          # barre passate a evaluate(): bastano per SMA200 e indicatori
WARMUP = 210
HOLD = 5
TRAINING_FRACTION = 0.7
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "backtest.json")
VARIANTS = {
    "breakout": "Breakout imminente",
    "momentum": "Momentum (MACD sopra il segnale)",
    "momentum_macd0": "Momentum + MACD sopra zero (regola precedente)",
    "reversal": "Reversal",
}


def simulate_trade(bars, i, atr_val, cfg):
    """Ingresso all'apertura di i+1. Ritorna il dizionario dell'operazione o None."""
    if i + 1 >= len(bars):
        return None
    entry = bars[i + 1]["o"]
    if entry <= 0:
        return None
    target, stop = entry + screeners.TARGET_ATR * atr_val, entry - screeners.STOP_ATR * atr_val
    last = min(i + HOLD, len(bars) - 1)
    exit_price, exit_idx, reason = None, last, "scadenza"
    for j in range(i + 1, last + 1):
        b = bars[j]
        if b["o"] <= stop and j > i + 1:          # apertura gia' sotto lo stop
            exit_price, exit_idx, reason = b["o"], j, "stop"
            break
        if b["l"] <= stop:
            exit_price, exit_idx, reason = stop, j, "stop"
            break
        if b["o"] >= target and j > i + 1:
            exit_price, exit_idx, reason = b["o"], j, "obiettivo"
            break
        if b["h"] >= target:
            exit_price, exit_idx, reason = target, j, "obiettivo"
            break
    if exit_price is None:
        if last < i + HOLD:          # dati finiti prima della scadenza: operazione ancora aperta
            return None
        exit_price = bars[last]["c"]
    d0 = datetime.strptime(bars[i + 1]["d"], "%Y-%m-%d")
    d1 = datetime.strptime(bars[exit_idx]["d"], "%Y-%m-%d")
    res = scanner.net_result(entry, exit_price, cfg, days=max((d1 - d0).days, 1))
    return {"entry_date": bars[i + 1]["d"], "exit_date": bars[exit_idx]["d"], "exit_idx": exit_idx,
            "entry": round(entry, 2), "exit": round(exit_price, 2), "reason": reason,
            "result_net": res["net"], "fees": res["fees"]}


def run_symbol(sym, bars, bench_by_date, cfg):
    trades = {k: [] for k in VARIANTS}
    busy_until = {k: -1 for k in VARIANTS}
    closed = {"open": False, "volume_share": 1.0}
    for i in range(WARMUP, len(bars) - 1):
        window = bars[max(0, i + 1 - WINDOW):i + 1]
        try:
            res = screeners.evaluate(sym, window, bench_by_date, [], closed, None)
        except (ValueError, ZeroDivisionError, IndexError):
            continue
        if not res:
            continue
        atr_val = res["breakout"]["atr"]
        flags = {
            "breakout": res["breakout"]["qualified"],
            "momentum": res["momentum"]["qualified"],
            "momentum_macd0": res["momentum"]["qualified"] and res["momentum"]["macd"] > 0,
            "reversal": res["reversal"]["qualified"],
        }
        for k, ok in flags.items():
            if ok and i > busy_until[k]:
                t = simulate_trade(bars, i, atr_val, cfg)
                if t:
                    t["symbol"] = sym
                    trades[k].append(t)
                    busy_until[k] = t.pop("exit_idx")
    return trades


def main():
    cfg = scanner.load_config()
    t0 = time.time()
    symbols = list(dict.fromkeys(scanner.UNIVERSE))
    print(f"Scarico {HISTORY} di dati per {len(symbols)} titoli...", flush=True)
    data = scanner.fetch_many(symbols, workers=6, rng=HISTORY)
    bench = screeners.clean_bars(scanner.fetch("QQQ", rng=HISTORY, retries=3))
    if not bench or len(bench) <= WARMUP + 100:
        print("Errore: storico di QQQ non disponibile o troppo corto.", file=sys.stderr)
        return 1
    bench_by_date = {b["d"]: b["c"] for b in bench}
    last_date = bench[-1]["d"]
    split_date = bench[WARMUP + int((len(bench) - WARMUP) * TRAINING_FRACTION)]["d"]
    all_trades = {k: [] for k in VARIANTS}
    valid = 0
    for n, sym in enumerate(symbols, 1):
        bars = screeners.clean_bars(data.get(sym))
        if not bars or scanner.validate_bars(bars, last_date):
            continue
        valid += 1
        for k, lst in run_symbol(sym, bars, bench_by_date, cfg).items():
            all_trades[k].extend(lst)
        if n % 25 == 0:
            print(f"  {n}/{len(symbols)} titoli ({time.time() - t0:.0f}s)", flush=True)
    results = {}
    for k, trades in all_trades.items():
        first = [t for t in trades if t["exit_date"] < split_date]
        second = [t for t in trades if t["entry_date"] >= split_date]
        reasons = {}
        for t in trades:
            reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
        results[k] = {"label": VARIANTS[k], "all": tradestats.summarize(trades),
                      "first_period": tradestats.summarize(first), "recent_period": tradestats.summarize(second),
                      "exits": reasons, "last_trades": sorted(trades, key=lambda t: t["entry_date"])[-10:]}
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "history": HISTORY,
           "from": bench[WARMUP]["d"], "split": split_date, "to": last_date, "symbols_valid": valid,
           "position_eur": cfg.get("position_eur"), "target_atr": screeners.TARGET_ATR,
           "stop_atr": screeners.STOP_ATR, "hold_days": HOLD,
           "note": "News Catalyst non testato: manca uno storico delle notizie.", "results": results,
           "elapsed_seconds": round(time.time() - t0, 1)}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    for k, r in results.items():
        a = r["all"]
        print(f"{r['label']:<48} operazioni {a.get('n', 0):>4} | vincenti {a.get('win', '-')}% | "
              f"netto medio {a.get('avg', '-')} EUR | PF {a.get('pf', '-')} | {a.get('verdict')}")
    print(f"Fatto in {time.time() - t0:.0f}s -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
