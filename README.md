# ProfitEngine

Algorithmic trading bot for Delta Exchange perpetual futures. Python, ccxt, pandas-ta.

Designed around a small seed capital (~$12 USDT / INR 1,000), conservative risk management, and a paper trading mode for evaluation before going live.

---

## What it does

Runs a continuous trading loop on BTC/USDT perpetuals (Delta Exchange India):

1. **Data feed** — fetches OHLCV candles at 5m/15m/1h from Delta Exchange via ccxt
2. **Signal generation** — evaluates two strategies in parallel:
   - *Scalper*: EMA9/EMA21 pullback + RSI filter, targets short momentum moves
   - *Momentum*: breakout detection with ADX trend filter and volume confirmation
3. **Risk management** — per-trade size capped at 2% account risk; daily stop-loss (5%) and daily profit lock (10%); principal protection flag
4. **Order execution** — market orders via ccxt unified API; SL/TP tracked and closed in the bot loop
5. **Portfolio tracking** — SQLite database, running P&L, position state
6. **Alerts** — Telegram notifications on trade opens/closes, errors, and daily summary at 21:00 IST

---

## Architecture

```
config.yaml + .env
       |
       v
   ProfitEngine (main.py)
       |
   ┌───┴──────────────────────────────────────┐
   │                                          │
DataFeed          RiskManager           Database (SQLite)
(ccxt OHLCV)      (sizing, limits)      (trades, balance)
   │                  │                       │
   v                  v                       │
SignalGenerator    Executor ──────────────────┘
(ScalperStrategy)  (open/close/SL-TP)
(MomentumStrategy)         │
                           v
                    TelegramAlerter
                    (trade alerts, daily report)
```

---

## Paper trading mode

Paper trading connects to the live exchange for real market prices but **does not place any real orders**. All positions and P&L are simulated locally using the same risk and execution logic as live mode.

This is the recommended starting point. Run paper mode for at least 3 days and review the daily Telegram reports before switching to live.

```bash
python main.py --paper
# or set PAPER_TRADING=true in .env
```

---

## Setup

**Requirements:** Python 3.11+

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# Edit .env with your Delta Exchange API keys and Telegram bot token
# For paper trading, you can leave API keys blank

# 3. (Optional) Get your Telegram chat ID
python get_telegram_id.py

# 4. Run
python main.py --paper      # paper trading (recommended first)
python main.py              # live trading
python main.py --backtest   # backtest strategies on historical data
```

---

## Configuration

All trading parameters are in `config.yaml` — leverage, strategy allocations, RSI/EMA periods, risk limits, daily report time. Credentials go in `.env` only.

Key settings:
- `exchange.default_leverage` — default 5x, max 20x
- `capital.max_risk_per_trade_pct` — max 2% of account per trade
- `capital.daily_stop_loss_pct` — halt trading if daily loss exceeds 5%
- `strategies.scalper.enabled` / `strategies.momentum.enabled` — toggle each

---

## Backtesting

Downloads historical 5m candles (via Binance public API, no auth needed) and runs strategy logic on them:

```bash
python main.py --backtest
```

Prints per-strategy results: trade count, win rate, total P&L, max drawdown, profit factor.

---

## Project structure

```
main.py                 -- main bot loop and entry point
config.yaml             -- all trading and strategy configuration
.env.example            -- environment variables template (copy to .env)
core/
  exchange.py           -- ccxt exchange client + paper trading simulation
  data_feed.py          -- OHLCV candle fetching
  signals.py            -- strategy orchestrator
  risk_manager.py       -- position sizing, daily limits, principal protection
  executor.py           -- order execution, SL/TP management
  portfolio.py          -- position tracking, balance sync
  alerts.py             -- Telegram notifications
  reporter.py           -- daily P&L report generation
  database.py           -- SQLite trade persistence
  health.py             -- connection monitoring, heartbeat
strategies/
  scalper.py            -- EMA/RSI scalper strategy
  momentum.py           -- breakout + ADX momentum strategy
  grid.py               -- grid trading (disabled by default)
  funding_rate.py       -- funding rate arbitrage (disabled by default)
backtest/
  engine.py             -- backtesting engine
utils/                  -- constants, helpers
get_telegram_id.py      -- utility to get your Telegram chat ID
```

---

## Disclaimer

This is an experimental, personal-use algorithmic trading system. It is not financial advice. Crypto derivatives trading with leverage carries significant risk of loss, including total loss of capital. Always paper trade first. Never risk money you cannot afford to lose.
