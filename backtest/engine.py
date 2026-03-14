"""
Backtesting engine: tests strategies on historical data before going live.
Downloads historical candles via ccxt and simulates trading.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd
import pandas_ta as ta

logger = logging.getLogger(__name__)


@dataclass
class BacktestTrade:
    entry_time: datetime = None
    exit_time: datetime = None
    symbol: str = ""
    side: str = ""
    entry_price: float = 0.0
    exit_price: float = 0.0
    stop_loss: float = 0.0
    take_profit: float = 0.0
    quantity: float = 0.0
    pnl_pct: float = 0.0
    pnl_usd: float = 0.0
    close_reason: str = ""


@dataclass
class BacktestResult:
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float = 0.0
    total_pnl_usd: float = 0.0
    total_pnl_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    profit_factor: float = 0.0
    avg_trade_pnl: float = 0.0
    best_trade: float = 0.0
    worst_trade: float = 0.0
    starting_capital: float = 0.0
    ending_capital: float = 0.0
    sharpe_approx: float = 0.0
    trades: list = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"\n{'='*50}\n"
            f"  BACKTEST RESULTS\n"
            f"{'='*50}\n"
            f"  Total Trades:    {self.total_trades}\n"
            f"  Win Rate:        {self.win_rate:.1f}%\n"
            f"  Wins/Losses:     {self.wins}/{self.losses}\n"
            f"  Total PnL:       ${self.total_pnl_usd:.4f} ({self.total_pnl_pct:.2f}%)\n"
            f"  Profit Factor:   {self.profit_factor:.2f}\n"
            f"  Max Drawdown:    {self.max_drawdown_pct:.2f}%\n"
            f"  Avg Trade PnL:   ${self.avg_trade_pnl:.4f}\n"
            f"  Best Trade:      ${self.best_trade:.4f}\n"
            f"  Worst Trade:     ${self.worst_trade:.4f}\n"
            f"  Starting Cap:    ${self.starting_capital:.2f}\n"
            f"  Ending Cap:      ${self.ending_capital:.2f}\n"
            f"{'='*50}\n"
        )


class BacktestEngine:
    """
    Candle-by-candle backtester.
    Iterates through historical data, passes each window to the strategy,
    and simulates order fills at SL/TP levels.
    """

    def __init__(self, starting_capital: float = 12.0, leverage: int = 5,
                 fee_pct: float = 0.05, risk_per_trade_pct: float = 2.0):
        self.starting_capital = starting_capital
        self.leverage = leverage
        self.fee_pct = fee_pct / 100
        self.risk_per_trade = risk_per_trade_pct / 100

    def run(self, strategy, df: pd.DataFrame, symbol: str) -> BacktestResult:
        """Iterate through DataFrame candle-by-candle and simulate trades."""
        capital = self.starting_capital
        peak_capital = capital
        max_dd = 0.0
        trades: list[BacktestTrade] = []
        in_trade = False
        current_trade: BacktestTrade = None

        # Disable time-based cooldown (backtest uses candle-index cooldown)
        strategy._cooldown_sec = 0
        strategy.last_signal_time = None
        strategy._last_signal_candle_idx = -9999

        df = self._add_indicators(df)

        if df.empty:
            logger.warning("DataFrame empty after adding indicators")
            return BacktestResult(starting_capital=self.starting_capital,
                                  ending_capital=capital)

        start_idx = 25  # Need enough candles for indicators

        for i in range(start_idx, len(df)):
            window = df.iloc[:i + 1]
            current_price = float(window.iloc[-1]["close"])
            candle_high = float(window.iloc[-1]["high"])
            candle_low = float(window.iloc[-1]["low"])
            candle_time = window.index[-1]

            # --- If in a trade, check SL/TP ---
            if in_trade and current_trade:
                hit_sl = False
                hit_tp = False

                if current_trade.side == "long":
                    if candle_low <= current_trade.stop_loss:
                        hit_sl = True
                    elif candle_high >= current_trade.take_profit:
                        hit_tp = True
                else:  # short
                    if candle_high >= current_trade.stop_loss:
                        hit_sl = True
                    elif candle_low <= current_trade.take_profit:
                        hit_tp = True

                if hit_tp:
                    current_trade = self._close_trade(
                        current_trade, current_trade.take_profit,
                        candle_time, "tp", capital)
                    capital += current_trade.pnl_usd
                    trades.append(current_trade)
                    in_trade = False
                elif hit_sl:
                    current_trade = self._close_trade(
                        current_trade, current_trade.stop_loss,
                        candle_time, "sl", capital)
                    capital += current_trade.pnl_usd
                    trades.append(current_trade)
                    in_trade = False

                # Track drawdown even during trades
                if capital > peak_capital:
                    peak_capital = capital
                dd = (peak_capital - capital) / peak_capital * 100 if peak_capital > 0 else 0
                max_dd = max(max_dd, dd)

                if in_trade:
                    continue  # Still in trade, skip signal generation

            # --- Not in trade: check for new signal ---
            if capital <= 0:
                break

            signal = strategy.analyze(window, symbol, current_price)

            if signal:
                current_trade = BacktestTrade(
                    entry_time=candle_time,
                    symbol=symbol,
                    side=signal.side,
                    entry_price=signal.entry_price,
                    stop_loss=signal.stop_loss,
                    take_profit=signal.take_profit,
                )
                in_trade = True

            # Track drawdown
            if capital > peak_capital:
                peak_capital = capital
            dd = (peak_capital - capital) / peak_capital * 100 if peak_capital > 0 else 0
            max_dd = max(max_dd, dd)

        # Close any remaining open trade at last price
        if in_trade and current_trade:
            last_price = float(df.iloc[-1]["close"])
            current_trade = self._close_trade(
                current_trade, last_price, df.index[-1], "end_of_data", capital)
            capital += current_trade.pnl_usd
            trades.append(current_trade)

        return self._compile_results(trades, capital, max_dd)

    def _close_trade(self, trade: BacktestTrade, exit_price: float,
                     exit_time, reason: str, capital: float) -> BacktestTrade:
        """Calculate PnL and finalize a trade."""
        if trade.side == "long":
            pnl_pct = (exit_price - trade.entry_price) / trade.entry_price
        else:
            pnl_pct = (trade.entry_price - exit_price) / trade.entry_price

        # Position sizing: risk-based
        sl_distance = abs(trade.entry_price - trade.stop_loss) / trade.entry_price
        risk_amount = capital * self.risk_per_trade

        if sl_distance > 0:
            position_value = risk_amount / sl_distance
        else:
            position_value = capital * 0.1

        # Cap position at max leveraged capital
        position_value = min(position_value, capital * self.leverage)
        pnl_usd = pnl_pct * position_value

        # Subtract round-trip fees
        fee = position_value * self.fee_pct * 2
        pnl_usd -= fee

        trade.exit_price = exit_price
        trade.exit_time = exit_time
        trade.quantity = position_value / trade.entry_price if trade.entry_price > 0 else 0
        trade.pnl_pct = pnl_pct * 100
        trade.pnl_usd = pnl_usd
        trade.close_reason = reason
        return trade

    def _compile_results(self, trades: list[BacktestTrade],
                         ending_capital: float,
                         max_dd: float) -> BacktestResult:
        if not trades:
            return BacktestResult(starting_capital=self.starting_capital,
                                  ending_capital=ending_capital)

        wins = [t for t in trades if t.pnl_usd > 0]
        losses = [t for t in trades if t.pnl_usd <= 0]
        gross_profit = sum(t.pnl_usd for t in wins)
        gross_loss = abs(sum(t.pnl_usd for t in losses))
        pnl_list = [t.pnl_usd for t in trades]

        return BacktestResult(
            total_trades=len(trades),
            wins=len(wins),
            losses=len(losses),
            win_rate=len(wins) / len(trades) * 100 if trades else 0,
            total_pnl_usd=sum(pnl_list),
            total_pnl_pct=((ending_capital - self.starting_capital)
                           / self.starting_capital * 100) if self.starting_capital > 0 else 0,
            max_drawdown_pct=max_dd,
            profit_factor=gross_profit / gross_loss if gross_loss > 0 else float("inf"),
            avg_trade_pnl=sum(pnl_list) / len(pnl_list) if pnl_list else 0,
            best_trade=max(pnl_list) if pnl_list else 0,
            worst_trade=min(pnl_list) if pnl_list else 0,
            starting_capital=self.starting_capital,
            ending_capital=ending_capital,
            trades=trades,
        )

    def _add_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        if "ema_9" not in df.columns:
            df = df.copy()
            df["ema_9"] = ta.ema(df["close"], length=9)
            df["ema_21"] = ta.ema(df["close"], length=21)
            df["ema_50"] = ta.ema(df["close"], length=50)
            df["rsi"] = ta.rsi(df["close"], length=14)
            df["atr"] = ta.atr(df["high"], df["low"], df["close"], length=14)
            df["vol_sma_20"] = ta.sma(df["volume"], length=20)

            bbands = ta.bbands(df["close"], length=20, std=2.0)
            if bbands is not None:
                df = df.join(bbands)

            adx = ta.adx(df["high"], df["low"], df["close"], length=14)
            if adx is not None:
                df = df.join(adx)

            df.dropna(inplace=True)
        return df


def download_historical_data(exchange_name: str, symbol: str,
                             timeframe: str = "5m",
                             limit: int = 1000) -> pd.DataFrame:
    """Download historical candles using ccxt (no API key needed for public data)."""
    import ccxt

    exchange_class = getattr(ccxt, exchange_name)
    exchange = exchange_class({"enableRateLimit": True})
    exchange.load_markets()

    ohlcv = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
    df = pd.DataFrame(ohlcv, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df.set_index("timestamp", inplace=True)

    logger.info(f"Downloaded {len(df)} candles for {symbol} ({timeframe}) from {exchange_name}")
    return df
