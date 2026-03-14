"""
ProfitEngine — Main Bot Loop
=============================
Fully automated crypto trading bot.
Runs 24/7, checks in once per day, grows ₹1,000 seed capital.

Usage:
  python main.py              # Run live/testnet bot
  python main.py --backtest   # Run backtests only
  python main.py --paper      # Paper trading mode (dry run)
"""

import os
import sys
import time
import signal
import logging
import logging.handlers
import argparse
from datetime import datetime, timezone, timedelta

import yaml
from dotenv import load_dotenv

from core.database import Database
from core.exchange import ExchangeClient
from core.data_feed import DataFeed
from core.signals import SignalGenerator
from core.risk_manager import RiskManager
from core.executor import Executor
from core.portfolio import Portfolio
from core.alerts import TelegramAlerter
from core.reporter import Reporter
from core.health import HealthMonitor
from utils.constants import BOT_NAME, BOT_VERSION
from utils.helpers import now_ist

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
def setup_logging(log_level: str = "INFO", log_file: str = "logs/bot.log"):
    os.makedirs(os.path.dirname(log_file), exist_ok=True)

    fmt = "%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s"
    datefmt = "%Y-%m-%d %H:%M:%S"

    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=50 * 1024 * 1024, backupCount=5,
    )
    file_handler.setFormatter(logging.Formatter(fmt, datefmt))

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(logging.Formatter(fmt, datefmt))

    logging.basicConfig(level=getattr(logging, log_level), handlers=[file_handler, console_handler])


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------
def load_config(path: str = "config.yaml") -> dict:
    with open(path, "r") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------
# Main Bot Class
# ---------------------------------------------------------------------------
class ProfitEngine:
    """
    The main trading bot. Orchestrates all components:
    Exchange → Data Feed → Signals → Risk Check → Executor → Portfolio → Reporter
    """

    def __init__(self, config: dict, paper_mode: bool = False):
        self.config = config
        self.paper_mode = paper_mode
        self.running = False
        self.logger = logging.getLogger("ProfitEngine")

        # Load environment variables
        load_dotenv()
        api_key = os.getenv("EXCHANGE_API_KEY", "")
        api_secret = os.getenv("EXCHANGE_API_SECRET", "")

        # Also check .env for PAPER_TRADING override
        if os.getenv("PAPER_TRADING", "").lower() in ("true", "1", "yes"):
            self.paper_mode = True

        # Initialize all components
        self.db = Database(config["database"]["url"])

        paper_balance = config["capital"]["principal_amount_usd"]

        self.exchange = ExchangeClient(
            exchange_name=config["exchange"]["name"],
            api_key=api_key,
            api_secret=api_secret,
            testnet=config["exchange"].get("testnet", False),
            market_type=config["exchange"]["market_type"],
            paper_mode=self.paper_mode,
            paper_balance=paper_balance,
        )

        self.data_feed = DataFeed(self.exchange)
        self.risk_manager = RiskManager(config, self.db)
        self.portfolio = Portfolio(self.exchange, self.db)
        self.executor = Executor(self.exchange, self.db, self.risk_manager, self.portfolio)

        self.signal_gen = SignalGenerator(config, self.data_feed)

        tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        tg_chat = os.getenv("TELEGRAM_CHAT_ID", "")
        self.alerter = TelegramAlerter(
            tg_token, tg_chat,
            enabled=config["telegram"]["enabled"],
        )

        self.reporter = Reporter(self.db, self.risk_manager, self.portfolio, self.alerter)
        self.health = HealthMonitor(self.exchange, self.db, self.alerter)

        # Scheduling
        self.cycle_interval = config["schedule"]["data_refresh_sec"]
        self.symbols = config["trading"]["symbols"]
        self.timeframe = config["trading"]["timeframes"]["primary"]
        self.report_time = config["schedule"]["report_time"]
        self._last_report_date = None
        self._last_day_reset = None

    def start(self):
        """Start the bot main loop."""
        self.running = True
        self.health.record_start()

        # Sync initial balance
        balance = self.portfolio.sync_balance()
        self.portfolio.starting_balance = balance
        self.risk_manager.update_balance(balance)
        self.risk_manager.start_new_day(balance)

        self.logger.info(f"""
╔══════════════════════════════════════════════════╗
║  {BOT_NAME} v{BOT_VERSION}                           ║
║  Balance: ${balance:.2f} USDT                      ║
║  Mode: {'PAPER (simulated orders, real prices)' if self.paper_mode else 'LIVE'}
║  Strategies: {[s.name for s in self.signal_gen.strategies]}
║  Symbols: {self.symbols}
╚══════════════════════════════════════════════════╝
        """)

        self.alerter.alert_system_start(balance, self.risk_manager.get_bot_state_label())

        # Main loop
        while self.running:
            try:
                self._run_cycle()
                time.sleep(self.cycle_interval)
            except KeyboardInterrupt:
                self.logger.info("Keyboard interrupt received, shutting down...")
                self.shutdown()
                break
            except Exception as e:
                self.logger.error(f"Cycle error: {e}", exc_info=True)
                self.health.consecutive_failures += 1
                if self.health.should_restart():
                    self.alerter.alert_critical("Bot Error", str(e))
                time.sleep(30)  # Back off on errors

    def _run_cycle(self):
        """Single iteration of the main loop."""
        self.health.heartbeat()

        # 1. Sync balance
        balance = self.portfolio.sync_balance()
        self.risk_manager.update_balance(balance)

        # 2. Day rollover check
        self._check_day_rollover(balance)

        # 3. Health check
        if not self.health.check_exchange_connection():
            return
        self.health.check_balance_sanity(balance, self.risk_manager.state.principal_usd)

        # 4. Get current prices for all symbols
        prices = {}
        for symbol in self.symbols:
            try:
                prices[symbol] = self.data_feed.get_current_price(symbol)
            except Exception as e:
                self.logger.warning(f"Price fetch failed for {symbol}: {e}")

        # 5. Check SL/TP for open positions
        self.portfolio.update_unrealized_pnl(prices)
        self.executor.check_and_close_sl_tp(prices)

        # 6. Generate signals and execute trades
        for symbol in self.symbols:
            if self.portfolio.has_position(symbol):
                continue  # Already in a trade on this symbol

            signal = self.signal_gen.generate(symbol, self.timeframe)
            if signal is None:
                continue

            tag = "[PAPER] " if self.paper_mode else ""
            self.logger.info(
                f"{tag}Signal: {signal.strategy_name} {signal.side} {symbol} "
                f"@ {signal.entry_price:.2f} (SL: {signal.stop_loss:.2f}, "
                f"TP: {signal.take_profit:.2f}, Conf: {signal.confidence:.2f})"
            )

            success = self.executor.open_position(
                symbol=symbol,
                side=signal.side,
                strategy=signal.strategy_name,
                entry_price=signal.entry_price,
                stop_loss=signal.stop_loss,
                take_profit=signal.take_profit,
            )

            if success:
                self.alerter.alert_trade_opened(
                    symbol, signal.side, signal.entry_price,
                    0, self.risk_manager.get_leverage(symbol),
                    signal.strategy_name,
                )

        # 7. Daily report check
        self._check_daily_report()

    def _check_day_rollover(self, balance: float):
        """Reset daily counters at midnight IST."""
        today = now_ist().strftime("%Y-%m-%d")
        if self._last_day_reset != today:
            self._last_day_reset = today
            self.portfolio.starting_balance = balance
            self.risk_manager.start_new_day(balance)
            self.logger.info(f"Day rollover: {today}")

    def _check_daily_report(self):
        """Send daily report at the configured time."""
        now = now_ist()
        today = now.strftime("%Y-%m-%d")

        if self._last_report_date == today:
            return

        report_hour, report_min = map(int, self.report_time.split(":"))
        if now.hour == report_hour and now.minute >= report_min:
            self._last_report_date = today
            report = self.reporter.send_daily_report()
            self.logger.info(f"Daily report sent:\n{report}")

    def shutdown(self):
        """Gracefully shut down the bot."""
        self.running = False
        tag = "[PAPER] " if self.paper_mode else ""
        self.logger.info(f"{tag}Shutting down...")

        if self.portfolio.open_position_count() > 0:
            self.logger.warning(f"{tag}Closing all open positions on shutdown")
            self.executor.close_all_positions("shutdown")

        self.health.record_stop("graceful")
        self.alerter.send(f"{tag}Bot stopped gracefully.")
        self.logger.info("Goodbye.")


# ---------------------------------------------------------------------------
# Backtest runner
# ---------------------------------------------------------------------------
def run_backtest(config: dict):
    """Download historical data and run backtests on all enabled strategies."""
    from backtest.engine import BacktestEngine, download_historical_data
    from strategies.scalper import ScalperStrategy
    from strategies.momentum import MomentumStrategy
    from utils.helpers import format_inr, usd_to_inr

    logger = logging.getLogger("Backtest")
    usd_inr = config["capital"].get("usd_inr_rate", 83.0)
    starting_usd = config["capital"]["principal_amount_usd"]

    print(f"\n{'='*60}")
    print(f"  PROFITENGINE BACKTEST")
    print(f"  Starting capital: ${starting_usd:.2f} ({format_inr(usd_to_inr(starting_usd, usd_inr))})")
    print(f"  Leverage: {config['exchange']['default_leverage']}x")
    print(f"{'='*60}\n")

    symbols_to_test = config["trading"]["symbols"][:2]
    exchange_name = "binance"

    for symbol in symbols_to_test:
        print(f"\nDownloading {symbol} 5m candles...")
        try:
            df = download_historical_data(exchange_name, symbol, "5m", limit=1500)
            print(f"  Got {len(df)} candles ({df.index[0]} -> {df.index[-1]})")
        except Exception as e:
            print(f"  FAILED: {e}")
            print("  Tip: pip install ccxt && check internet connection")
            continue

        engine = BacktestEngine(
            starting_capital=starting_usd,
            leverage=config["exchange"]["default_leverage"],
            fee_pct=0.03,  # Delta Exchange maker=0.025%, taker=0.05%. Blend=0.03%
            risk_per_trade_pct=config["capital"]["max_risk_per_trade_pct"],
        )

        strat_cfg = config.get("strategies", {})

        # Test scalper
        if strat_cfg.get("scalper", {}).get("enabled", True):
            scalper = ScalperStrategy(strat_cfg.get("scalper", {}))
            result = engine.run(scalper, df.copy(), symbol)
            _print_result(f"SCALPER on {symbol}", result, usd_inr)

        # Test momentum
        if strat_cfg.get("momentum", {}).get("enabled", True):
            momentum = MomentumStrategy(strat_cfg.get("momentum", {}))
            result = engine.run(momentum, df.copy(), symbol)
            _print_result(f"MOMENTUM on {symbol}", result, usd_inr)

    print(f"\n{'='*60}")
    print("  BACKTEST COMPLETE")
    print(f"{'='*60}\n")


def _print_result(label: str, result, usd_inr: float):
    """Pretty-print a backtest result with INR equivalents."""
    from utils.helpers import format_inr, usd_to_inr

    end_inr = usd_to_inr(result.ending_capital, usd_inr)
    pnl_inr = usd_to_inr(result.total_pnl_usd, usd_inr)

    status = "PASS" if (
        result.total_trades >= 20
        and result.win_rate >= 50
        and result.total_pnl_usd > 0
        and result.max_drawdown_pct < 25
    ) else "NEEDS TUNING"

    print(f"\n  --- {label} [{status}] ---")
    print(f"  Trades:       {result.total_trades}  (target: >=20)")
    print(f"  Win Rate:     {result.win_rate:.1f}%  (target: >=50%)")
    print(f"  Wins/Losses:  {result.wins}/{result.losses}")
    print(f"  Total PnL:    ${result.total_pnl_usd:.4f} ({format_inr(pnl_inr)})  (target: >0)")
    print(f"  PnL %:        {result.total_pnl_pct:.2f}%")
    print(f"  Max Drawdown: {result.max_drawdown_pct:.2f}%  (target: <25%)")
    print(f"  Profit Factor:{result.profit_factor:.2f}")
    print(f"  Avg Trade:    ${result.avg_trade_pnl:.4f}")
    print(f"  Best Trade:   ${result.best_trade:.4f}")
    print(f"  Worst Trade:  ${result.worst_trade:.4f}")
    print(f"  Starting:     ${result.starting_capital:.2f}")
    print(f"  Ending:       ${result.ending_capital:.2f} ({format_inr(end_inr)})")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description=f"{BOT_NAME} v{BOT_VERSION}")
    parser.add_argument("--backtest", action="store_true", help="Run backtests")
    parser.add_argument("--paper", action="store_true", help="Paper trading mode")
    parser.add_argument("--config", default="config.yaml", help="Config file path")
    args = parser.parse_args()

    config = load_config(args.config)

    setup_logging(
        config.get("logging", {}).get("level", "INFO"),
        config.get("logging", {}).get("file", "logs/bot.log"),
    )

    if args.backtest:
        run_backtest(config)
        return

    # Graceful shutdown on Ctrl+C / SIGTERM
    bot = ProfitEngine(config, paper_mode=args.paper)

    def signal_handler(signum, frame):
        bot.shutdown()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    bot.start()


if __name__ == "__main__":
    main()
