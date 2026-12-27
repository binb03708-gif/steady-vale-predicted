#!/usr/bin/env python3
"""Steady Vale — predicted.gg US equities paper bot (make.fun candidate).

Design goal: the bounty ranks by annualized MPPM(gamma=10) over five NYSE
sessions and paid places must beat the zero-excess-return cash floor
(MPPM > 0). Gamma=10 punishes variance hard, so this bot deliberately runs
LOW gross exposure, diversified across liquid single stocks only, with
volatility targeting and drawdown de-risking. It is a steady compounder,
not a lottery ticket.

Safety: dry-run by default. Live mode requires BOTH --live and the
CT_API_KEY environment variable (official name; PREDICTED_API_KEY legacy alias). No keys are stored in this repo.
Asset purity: single US stocks only (no crypto, options, FX, ETFs).
Every race order is tagged client_order_id = mf1.<commit8>.<n>.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, math, os, shutil, statistics, sys
from dataclasses import dataclass, field
from pathlib import Path

UNIVERSE = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "JPM", "XOM", "UNH", "HD"]
COMMIT8 = os.environ.get("STEADY_COMMIT8", "00000000")  # placeholder: set to final pushed HEAD commit8 before any live order
MAX_NAME_WEIGHT = 0.12        # per-stock cap
TARGET_GROSS = 0.35           # vol-targeted gross exposure (cash earns the par floor)
MAX_TURNOVER = 0.20           # per rebalance, fraction of equity
DRIFT_BAND = 0.02             # ignore rebalances smaller than this


@dataclass
class Bar:
    date: str
    closes: dict[str, float]


def load_bars(path: str) -> list[Bar]:
    by_date: dict[str, dict[str, float]] = {}
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            if row["symbol"] in UNIVERSE:
                by_date.setdefault(row["date"], {})[row["symbol"]] = float(row["close"])
    return [Bar(d, by_date[d]) for d in sorted(by_date)]


def returns(series: list[float]) -> list[float]:
    return [series[i] / series[i - 1] - 1.0 for i in range(1, len(series))]


def target_weights(bars: list[Bar], equity: float, peak_equity: float) -> dict[str, float]:
    """Momentum tilt, inverse-vol sizing, drawdown brake. Deterministic."""
    if len(bars) < 25:
        return {}
    scores: dict[str, float] = {}
    for sym in UNIVERSE:
        px = [b.closes[sym] for b in bars if sym in b.closes]
        if len(px) < 25:
            continue
        mom5 = px[-1] / px[-6] - 1.0
        mom20 = px[-1] / px[-21] - 1.0
        vol = statistics.pstdev(returns(px[-21:])) or 1e-6
        trend = 1.0 if px[-1] > sum(px[-20:]) / 20 else 0.35   # only lean into uptrends
        score = (0.6 * mom5 + 0.4 * mom20) * trend / max(vol, 0.004)
        if score > 0:
            scores[sym] = score
    if not scores:
        return {}  # cash: MPPM par floor is 0, do not force trades
    total = sum(scores.values())
    weights = {s: min(MAX_NAME_WEIGHT, TARGET_GROSS * v / total) for s, v in scores.items()}
    drawdown = 1.0 - equity / peak_equity if peak_equity > 0 else 0.0
    brake = 0.0 if drawdown > 0.06 else 0.5 if drawdown > 0.03 else 1.0
    return {s: w * brake for s, w in weights.items() if w * brake > 0.005}


def plan_orders(weights: dict[str, float], positions: dict[str, float],
                prices: dict[str, float], equity: float, start_n: int = 1) -> list[dict]:
    orders, turnover = [], 0.0
    for sym in sorted(set(weights) | set(positions)):
        if sym not in prices or prices[sym] <= 0:
            continue
        target_usd = weights.get(sym, 0.0) * equity
        delta_usd = target_usd - positions.get(sym, 0.0)
        if abs(delta_usd) < DRIFT_BAND * equity and abs(delta_usd) < 250:
            continue
        if turnover + abs(delta_usd) > MAX_TURNOVER * equity and orders:
            continue
        turnover += abs(delta_usd)
        orders.append({
            "symbol": sym,
            "side": "buy" if delta_usd > 0 else "sell",
            "notional_usd": round(abs(delta_usd), 2),
            "qty": round(abs(delta_usd) / prices[sym], 6),
            "type": "limit",
            "limit_price": round(prices[sym] * (1.001 if delta_usd > 0 else 0.999), 2),
            "client_order_id": f"mf1.{COMMIT8}.{start_n + len(orders)}",
            # Official wire payload: decimal strings, notional XOR qty.
            "wire": {
                "client_order_id": f"mf1.{COMMIT8}.{start_n + len(orders)}",
                "symbol": sym, "asset_class": "stock",
                "side": "buy" if delta_usd > 0 else "sell",
                "notional": f"{abs(delta_usd):.2f}", "type": "limit",
                "limit_price": f"{prices[sym] * (1.001 if delta_usd > 0 else 0.999):.2f}",
                "time_in_force": "day",
            },
        })
    return orders


def mppm_approx(daily_returns: list[float], gamma: float = 10.0) -> float:
    """Goetzmann et al. MPPM approximation, annualized at 252 days."""
    if not daily_returns:
        return 0.0
    vals = [max(1.0 + r, 1e-9) ** (1.0 - gamma) for r in daily_returns]
    return (1.0 / (1.0 - gamma)) * math.log(sum(vals) / len(vals)) * 252


def backtest(bars: list[Bar], equity0: float = 100_000.0, cost_bps: float = 2.0) -> dict:
    equity, peak, positions, daily, fills = equity0, equity0, {}, [], 0
    for i in range(25, len(bars)):
        weights = target_weights(bars[:i], equity, peak)
        prices = bars[i - 1].closes
        orders = plan_orders(weights, positions, prices, equity)
        for o in orders:
            signed = o["notional_usd"] if o["side"] == "buy" else -o["notional_usd"]
            positions[o["symbol"]] = positions.get(o["symbol"], 0.0) + signed
            equity -= o["notional_usd"] * cost_bps / 10_000
            fills += 1
        day_ret = 0.0
        for sym, usd in list(positions.items()):
            if sym in bars[i].closes and sym in prices and prices[sym] > 0:
                r = bars[i].closes[sym] / prices[sym] - 1.0
                day_ret += (usd / equity) * r
                positions[sym] = usd * (1.0 + r)
        equity *= (1.0 + day_ret)
        peak = max(peak, equity)
        daily.append(day_ret)
    curve_peak, max_dd, eq = equity0, 0.0, equity0
    for r in daily:
        eq *= (1.0 + r); curve_peak = max(curve_peak, eq)
        max_dd = max(max_dd, 1.0 - eq / curve_peak)
    vol = (statistics.pstdev(daily) * math.sqrt(252)) if len(daily) > 1 else 0.0
    return {
        "days": len(daily), "fills": fills,
        "total_return_pct": round((equity / equity0 - 1) * 100, 4),
        "annualized_vol_pct": round(vol * 100, 4),
        "max_drawdown_pct": round(max_dd * 100, 4),
        "mppm_gamma10_approx_annualized": round(mppm_approx(daily), 6),
        "final_equity": round(equity, 2),
    }


def synthetic_bars(days: int = 252, seed: int = 20261226) -> list[Bar]:
    """Deterministic synthetic prices for self-test ONLY (not market data)."""
    state = seed
    def rnd() -> float:
        nonlocal state
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        return state / 0xFFFFFFFF
    px = {s: 80.0 + 37.0 * i for i, s in enumerate(UNIVERSE)}
    drift = {s: (rnd() - 0.42) * 0.0016 for s in UNIVERSE}
    bars = []
    for d in range(days):
        market = (rnd() - 0.485) * 0.011
        closes = {}
        for s in UNIVERSE:
            shock = market + (rnd() - 0.5) * 0.018 + drift[s]
            px[s] = max(5.0, px[s] * (1.0 + shock))
            closes[s] = round(px[s], 4)
        bars.append(Bar(f"synthetic-{d:03d}", closes))
    return bars


def copy_bind_file() -> str:
    src = Path(__file__).with_name("PREDICTED.json")
    if not src.exists():
        return "PREDICTED.json not present yet (main account binds the fresh agent; not fabricated here)"
    out = Path("/output"); out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out / "PREDICTED.json")
    return "PREDICTED.json copied to /output/PREDICTED.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", help="CSV with date,symbol,close (your own market data feed)")
    ap.add_argument("--self-test", action="store_true", help="deterministic synthetic backtest")
    ap.add_argument("--live", action="store_true", help="actually place paper orders (needs env key)")
    ap.add_argument("--save-receipts", action="store_true",
                    help="save planned orders via runner (idempotent, locked)")
    args = ap.parse_args()
    print(copy_bind_file())
    bars = load_bars(args.bars) if args.bars else synthetic_bars()
    if args.self_test or not args.bars:
        result = backtest(bars)
        result["data"] = "synthetic deterministic self-test, not market data"
        print(json.dumps(result, indent=2, sort_keys=True))
        print("result_sha256:", hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest())
        return 0
    weights = target_weights(bars, 100_000.0, 100_000.0)
    orders = plan_orders(weights, {}, bars[-1].closes, 100_000.0)
    print(json.dumps({"target_weights": weights, "planned_orders": orders}, indent=2))
    if args.save_receipts:
        import runner
        for o in orders:
            runner.save_receipt(Path(__file__).resolve().parent / "receipts",
                                "dry-run", {**o, "mode": "dry-run",
                                            "order_type": o.get("type", ""),
                                            "counts_in_race": True})
        print(f"saved {len(orders)} planned-order receipts")
    if not args.live:
        print("DRY RUN: no orders placed. Re-run with --live and the API key env var set to trade on paper.")
        return 0
    if not (os.environ.get("CT_API_KEY") or os.environ.get("PREDICTED_API_KEY")):
        print("Refusing live mode: no API key env var set (key_ready=False).", file=sys.stderr)
        return 2
    if COMMIT8 == "00000000":
        print("Refusing live mode: STEADY_COMMIT8 not set to final pushed HEAD.", file=sys.stderr)
        return 2
    print("Live adapter intentionally stops here: payload fields are verified "
          "(see runner.build_wire_payload) but placement stays with the main "
          "account (key injection + bind ids) until it enables sending.",
          file=sys.stderr)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
