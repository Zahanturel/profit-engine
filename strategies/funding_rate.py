"""
Funding Rate Arbitrage Strategy.

Logic:
- Monitors perpetual futures funding rates
- When funding rate is high positive → shorts collect funding from longs
- When funding rate is high negative → longs collect from shorts
- Enters positions to capture funding payments
- Can be combined with spot hedge for delta-neutral exposure
"""

import logging
import time
from typing import Optional

import pandas as pd
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


class FundingRateStrategy(BaseStrategy):
    """Captures funding rate payments on perpetual futures."""

    def __init__(self, config: dict):
        super().__init__("funding_rate", config)
        self.min_funding_rate = config.get("min_funding_rate", 0.01) / 100
        self.hedge_on_spot = config.get("hedge_on_spot", False)

    def analyze(self, df: pd.DataFrame, symbol: str,
                current_price: float, funding_rate: float = None) -> Optional[Signal]:
        if not self.enabled:
            return None

        if funding_rate is None:
            return None

        candle_idx = len(df) if len(df) > 0 else 0
        if self.is_on_cooldown_candles(candle_idx):
            return None

        abs_rate = abs(funding_rate)
        if abs_rate < self.min_funding_rate:
            return None

        atr = df.iloc[-1].get("atr", current_price * 0.01) if len(df) > 0 else current_price * 0.01
        if pd.isna(atr) or atr <= 0:
            atr = current_price * 0.01

        signal = None

        # High positive funding → shorts earn, so go short
        if funding_rate > self.min_funding_rate:
            sl = current_price + atr * 3  # Wide stop for funding trades
            tp = current_price - atr * 1  # Tight TP, main income is from funding
            signal = Signal(
                symbol=symbol,
                side="short",
                entry_price=current_price,
                stop_loss=sl,
                take_profit=tp,
                strategy_name=self.name,
                confidence=min(abs_rate / 0.001, 1.0),
                metadata={
                    "funding_rate": funding_rate,
                    "annualized_apy": abs_rate * 3 * 365 * 100,
                    "type": "funding_capture",
                },
            )

        # High negative funding → longs earn, so go long
        elif funding_rate < -self.min_funding_rate:
            sl = current_price - atr * 3
            tp = current_price + atr * 1
            signal = Signal(
                symbol=symbol,
                side="long",
                entry_price=current_price,
                stop_loss=sl,
                take_profit=tp,
                strategy_name=self.name,
                confidence=min(abs_rate / 0.001, 1.0),
                metadata={
                    "funding_rate": funding_rate,
                    "annualized_apy": abs_rate * 3 * 365 * 100,
                    "type": "funding_capture",
                },
            )

        if signal:
            self.record_signal(time.time(), candle_idx)
            logger.info(f"Funding rate signal: {funding_rate:.6f} on {symbol}")

        return signal
