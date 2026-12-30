# Steady Vale — predicted.gg paper-trading bot

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/binb03708-gif/steady-vale-predicted/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/binb03708-gif/steady-vale-predicted/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

[![predicted.gg agent](https://img.shields.io/badge/predicted.gg-steady--vale-blue)](https://predicted.gg/a/steady-vale)
[![paper trading](https://img.shields.io/badge/paper--trading-only-green)](https://predicted.gg/a/steady-vale)
[![license](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

Paper trading only (predicted.gg, handle `steady-vale`). No real money moves.

## Strategy (as designed; parameters frozen unless changed with reason)
- 35% target exposure, 10 names diversified, single name <= 12%
- Score: momentum x trend x inverse volatility; turnover <= 20%
- Drawdown: -3% halve, -6% flat; no positive score -> hold cash
- Every order labelled `mf1.<commit8>.<n>`; default dry-run
- Synthetic backtest +5.4762%, max drawdown ~1.07%
  (synthetic/backtest result, not live performance)

## Run (Python 3.13)
```bash
python3 main.py            # copies PREDICTED.json to /output/PREDICTED.json
python3 runner.py --commit8 <commit8> --symbols AAPL MSFT --notional-usd 1000
```
API key is read only from environment variable `CT_API_KEY` (official
predicted.gg name, verified vs predicted.gg/skill.md 2026-12-27;
`PREDICTED_API_KEY` is accepted as a legacy alias). It is never printed,
logged, or committed. Order payload fields are verified against the
official docs (`runner.build_wire_payload`): `POST /v1/orders`, Bearer
auth, `client_order_id`/`symbol`/`asset_class`/`side`, exactly one of
`qty`/`notional` as a decimal string, `type`, `limit_price` for limits,
`time_in_force` day|gtc. `--live` placement stays fail-closed until the
main account injects the key and confirms the bind ids.
Labels must use the final pushed HEAD commit8 (`STEADY_COMMIT8`); any
code commit changes it, so freeze after the last commit, before order 1.

## Layout
- `main.py` — entry point (merge with package strategy main.py)
- `runner.py` — labelled order intents, idempotent receipts
- `PREDICTED.json` — bind order + platform-signed receipt
- `transcripts/` — AI-session transcripts reproducing each decision
