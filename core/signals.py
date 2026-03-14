"""
Signal aggregator: collects signals from all strategies and picks the best one.
"""

import logging
from typing import Optional

import pandas as pd

from strategies.base import BaseStrategy, Signal
from strategies.scalper import ScalperStrategy
from strategies.momentum import MomentumStrategy
from strategies.grid import GridStrategy
from strategies.funding_rate import FundingRateStrategy
from core.data_feed import DataFeed

logger = logging.getLogger(__name__)


class SignalGenerator:
    """Runs all enabled strategies and returns the highest-confidence signal."""

    def __init__(self, config: dict, data_feed: DataFeed):
        self.data_feed = data_feed
        self.strategies: list[BaseStrategy] = []

        strat_cfg = config.get("strategies", {})

        if strat_cfg.get("scalper", {}).get("enabled", False):
            self.strategies.append(ScalperStrategy(strat_cfg["scalper"]))

        if strat_cfg.get("momentum", {}).get("enabled", False):
            self.strategies.append(MomentumStrategy(strat_cfg["momentum"]))

        if strat_cfg.get("grid", {}).get("enabled", False):
            self.strategies.append(GridStrategy(strat_cfg["grid"]))

        if strat_cfg.get("funding_rate", {}).get("enabled", False):
            self.strategies.append(FundingRateStrategy(strat_cfg["funding_rate"]))

        logger.info(f"Signal generator loaded {len(self.strategies)} strategies: "
                     f"{[s.name for s in self.strategies]}")

    def generate(self, symbol: str, timeframe: str = "5m") -> Optional[Signal]:
        """
        Run all strategies against the latest data for a symbol.
        Returns the single best signal (highest confidence), or None.
        """
        try:
            df = self.data_feed.get_candles(symbol, timeframe, limit=100)
        except Exception as e:
            logger.error(f"Failed to get candles for {symbol}: {e}")
            return None

        if df is None or df.empty:
            return None

        current_price = self.data_feed.get_current_price(symbol)
        if current_price <= 0:
            return None

        funding_rate = self.data_feed.get_funding_rate(symbol)

        signals: list[Signal] = []

        for strategy in self.strategies:
            try:
                if isinstance(strategy, FundingRateStrategy):
                    sig = strategy.analyze(df, symbol, current_price, funding_rate)
                else:
                    sig = strategy.analyze(df, symbol, current_price)

                if sig:
                    signals.append(sig)
                    logger.info(
                        f"Signal from {strategy.name}: {sig.side} {symbol} "
                        f"@ {sig.entry_price} (conf: {sig.confidence:.2f})"
                    )
            except Exception as e:
                logger.error(f"Strategy {strategy.name} error on {symbol}: {e}")

        if not signals:
            return None

        # Pick highest confidence
        best = max(signals, key=lambda s: s.confidence)
        logger.info(f"Best signal: {best.strategy_name} {best.side} {best.symbol} "
                     f"(confidence: {best.confidence:.2f})")
        return best
