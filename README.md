# Steady Vale — predicted.gg paper-trading bot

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
API key is read only from environment variable `CT_API_KEY`.
It is never printed, logged, or committed. `--live` stays fail-closed
until official starter payload fields are verified.

## Layout
- `main.py` — entry point (merge with package strategy main.py)
- `runner.py` — labelled order intents, idempotent receipts
- `PREDICTED.json` — bind order + platform-signed receipt
- `transcripts/` — AI-session transcripts reproducing each decision
