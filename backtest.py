#!/usr/bin/env python3
"""Confronta varianti di strategia senza modificare i dati o la configurazione live.

Metodo (train/test):
  - scarica lo storico (default 5 anni) di tutti i titoli dell'universo e di QQQ;
  - rifa' girare ogni variante giorno per giorno con le stesse regole dello scanner;
  - sceglie la variante migliore sul 70% piu' vecchio dei dati (training);
  - la conferma solo se supera le soglie anche sul 30% piu' recente (test),
    che non e' mai stato usato per scegliere.

Uso:
    python backtest.py            # storico di 5 anni
    python backtest.py 3y         # storico di 3 anni (piu' veloce)

Non scrive nulla in config.json ne' in docs/data.json: stampa solo i risultati.
"""
import json
import sys
import time

import scanner
import tradestats


HISTORY = sys.argv[1] if len(sys.argv) > 1 else "5y"
WORKERS = 6
WARMUP = 210                 # sedute necessarie per SMA200 e indicatori
TRAINING_FRACTION = 0.7

VARIANTS = {
    "breakout": {
        "base": {},
        "volume_selettivo": {"min_vol_ratio": 1.5},
        "selettivo": {
            "min_vol_ratio": 1.5,
            "max_extension_atr": 1.4,
            "min_close_position": 0.7,
            "rel_strength_tol": 0.0,
            "market_tolerance_pct": 0.0,
        },
    },
    "rimbalzo": {
        "base": {},
        "piu_conferme": {"min_confirmations": 3},
        "selettivo": {
            "min_confirmations": 3,
            "max_pullback_pct": 0.20,
            "vol_confirm_ratio": 1.0,
            "market_tolerance_pct": 0.0,
        },
    },
}


def check_bars(bars, last_date):
    """Usa i controlli di qualita' dello scanner se esistono, altrimenti un controllo minimo."""
    validate = getattr(scanner, "validate_bars", None)
    if validate:
        return validate(bars, last_date)
    if len(bars) <= WARMUP:
        return "storico insufficiente"
    return None


def simulate(name, variant, data, bench, bench_idx, cfg):
    test_cfg = {**cfg, name: {**cfg[name], **VARIANTS[name][variant]}}
    trades = []
    for symbol in scanner.UNIVERSE:
        bars = data.get(symbol)
        if bars:
            trades.extend(
                scanner.backtest_symbol(name, symbol, bars, test_cfg, bench, bench_idx)
            )
    return trades


def summarize_period(trades, split_date, is_test):
    if is_test:
        selected = [t for t in trades if t["entry_date"] >= split_date]
    else:
        # solo operazioni gia' chiuse prima del periodo test: nessun prezzo "futuro" nel training
        selected = [t for t in trades if t["exit_date"] < split_date]
    return tradestats.summarize(selected)


def eligible(stats, rules):
    return (
        stats.get("n", 0) >= rules["min_trades"]
        and stats.get("avg", float("-inf")) > rules["min_avg_net_eur"]
        and stats.get("pf") is not None
        and stats["pf"] >= rules["min_profit_factor"]
    )


def main():
    cfg = scanner.load_config()
    enabled = [name for name in scanner.STRATEGIES if cfg[name]["enabled"]]
    if not enabled:
        print("Nessuna strategia attiva in config.json.")
        return 1

    start = time.time()
    print(f"Scarico {HISTORY} di dati per {len(scanner.UNIVERSE)} titoli...")
    data = scanner.fetch_many(scanner.UNIVERSE, workers=WORKERS, rng=HISTORY)
    bench = scanner.fetch("QQQ", rng=HISTORY, retries=3)
    if not bench:
        print("Errore: impossibile scaricare lo storico di QQQ.", file=sys.stderr)
        return 1

    last_date = bench[-1]["d"]
    valid, discarded = {}, []
    for symbol, bars in data.items():
        reason = check_bars(bars, last_date) if bars else "download non riuscito"
        if reason:
            discarded.append((symbol, reason))
        else:
            valid[symbol] = bars

    if len(valid) < 10:
        print(f"Errore: solo {len(valid)} titoli validi su {len(scanner.UNIVERSE)}.",
              file=sys.stderr)
        return 1

    if len(bench) <= WARMUP + 100:
        print("Errore: storico insufficiente per un test train/test.", file=sys.stderr)
        return 1

    split_idx = WARMUP + int((len(bench) - WARMUP) * TRAINING_FRACTION)
    split_date = bench[split_idx]["d"]
    bench_idx = scanner._bench_index(bench)
    print(f"Training: {bench[WARMUP]['d']} -> {split_date} | Test: {split_date} -> {last_date}")
    results = {}

    for name in enabled:
        results[name] = {}
        for variant in VARIANTS[name]:
            t0 = time.time()
            print(f"[{scanner.LABELS[name]}] Variante: {variant}...", flush=True)
            trades = simulate(name, variant, valid, bench, bench_idx, cfg)
            results[name][variant] = {
                "training": summarize_period(trades, split_date, False),
                "test": summarize_period(trades, split_date, True),
            }
            print(f"   {len(trades)} operazioni simulate in {time.time() - t0:.0f}s", flush=True)

    recommendations = {}
    rules = cfg["backtest"]
    for name, variants in results.items():
        candidates = [
            (variant, result["training"])
            for variant, result in variants.items()
            if eligible(result["training"], rules)
        ]
        if not candidates:
            recommendations[name] = {
                "variant": None,
                "reason": "nessuna variante supera le soglie sul periodo di training",
            }
            continue

        selected, _ = max(
            candidates,
            key=lambda item: (item[1]["avg"], item[1]["pf"], item[1]["mdd"]),
        )
        test_stats = variants[selected]["test"]
        passes_test = eligible(test_stats, rules)
        recommendations[name] = {
            "variant": selected if passes_test else None,
            "selected_on_training": selected,
            "test": test_stats,
            "reason": None if passes_test else
                "la variante selezionata non supera le soglie sul periodo test",
        }

    output = {
        "history": HISTORY,
        "from": bench[WARMUP]["d"],
        "split": split_date,
        "to": last_date,
        "symbols_valid": len(valid),
        "symbols_discarded": len(discarded),
        "training_fraction": TRAINING_FRACTION,
        "parameter_overrides": VARIANTS,
        "results": results,
        "recommendations": recommendations,
        "elapsed_seconds": round(time.time() - start, 1),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))

    if discarded:
        print("Titoli scartati: " + ", ".join(
            f"{symbol} ({reason})" for symbol, reason in discarded[:20]
        ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
