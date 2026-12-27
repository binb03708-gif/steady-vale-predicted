"""Boundary + determinism tests. Run: python3 test_bot.py (twice)."""
import hashlib, json
import main as bot

def check(name, ok):
    print(("PASS " if ok else "FAIL ") + name)
    assert ok, name

bars = bot.synthetic_bars()
r1, r2 = bot.backtest(bars), bot.backtest(bot.synthetic_bars())
check("double-run deterministic", r1 == r2)
print(json.dumps(r1, indent=2, sort_keys=True))
print("result_sha256:", hashlib.sha256(json.dumps(r1, sort_keys=True).encode()).hexdigest())

w = bot.target_weights(bars, 100_000, 100_000)
check("weights within caps", all(v <= bot.MAX_NAME_WEIGHT + 1e-9 for v in w.values()))
check("gross exposure bounded", sum(w.values()) <= bot.TARGET_GROSS + 1e-9)
check("stocks only", set(w) <= set(bot.UNIVERSE))
check("drawdown brake flats at -7%", bot.target_weights(bars, 93_000, 100_000) == {})
check("short history -> cash", bot.target_weights(bars[:10], 100_000, 100_000) == {})
check("mppm of flat cash is 0", abs(bot.mppm_approx([0.0] * 5)) < 1e-12)
check("mppm punishes variance", bot.mppm_approx([0.02, -0.02] * 5) < bot.mppm_approx([0.001] * 10))

orders = bot.plan_orders({"AAPL": 0.10, "MSFT": 0.10}, {}, {"AAPL": 200.0, "MSFT": 400.0}, 100_000)
check("orders tagged mf1.<commit8>.<n>",
      all(o["client_order_id"].startswith(f"mf1.{bot.COMMIT8}.") for o in orders) and len(orders) == 2)
check("turnover cap respected",
      sum(o["notional_usd"] for o in orders) <= bot.MAX_TURNOVER * 100_000 + 1e-9)
check("no orders inside drift band",
      bot.plan_orders({"AAPL": 0.001}, {"AAPL": 100.0}, {"AAPL": 200.0}, 100_000) == [])
print("all tests passed")
