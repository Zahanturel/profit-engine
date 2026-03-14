"""
Base strategy class. All strategies inherit from this.
"""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)


@dataclass
class Signal:
    """A trading signal emitted by a strategy."""
    symbol: str
    side: str              # "long" or "short"
    entry_price: float
    stop_loss: float
    take_profit: float
    strategy_name: str
    confidence: float = 0.0  # 0.0 to 1.0
    metadata: dict = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


class BaseStrategy(ABC):
    """Abstract base class for all trading strategies."""

    def __init__(self, name: str, config: dict):
        self.name = name
        self.config = config
        self.enabled = config.get("enabled", True)
        self.allocation_pct = config.get("allocation_pct", 100.0)
        self._cooldown_sec = config.get("cooldown_seconds", 30)

        # Time-based cooldown for live trading
        self.last_signal_time = None
        # Candle-index cooldown for backtesting (counts candles, not seconds)
        self._cooldown_candles = config.get("cooldown_candles", 3)
        self._last_signal_candle_idx = -9999

        self.debug = config.get("debug", False)
        self._no_signal_count = 0

    @abstractmethod
    def analyze(self, df: pd.DataFrame, symbol: str,
                current_price: float) -> Optional[Signal]:
        pass

    def is_on_cooldown(self, current_time: float) -> bool:
        """Time-based cooldown for live trading."""
        if self.last_signal_time is None:
            return False
        return (current_time - self.last_signal_time) < self._cooldown_sec

    def is_on_cooldown_candles(self, candle_idx: int) -> bool:
        """Candle-index cooldown for backtesting."""
        return (candle_idx - self._last_signal_candle_idx) < self._cooldown_candles

    def record_signal(self, current_time: float, candle_idx: int = -1):
        self.last_signal_time = current_time
        if candle_idx >= 0:
            self._last_signal_candle_idx = candle_idx
        self._no_signal_count = 0

    def track_no_signal(self, df: pd.DataFrame):
        """Debug: track why signals aren't firing."""
        self._no_signal_count += 1
        if self.debug and self._no_signal_count % 50 == 0:
            latest = df.iloc[-1] if len(df) > 0 else {}
            logger.debug(
                f"[{self.name}] No signal for {self._no_signal_count} candles | "
                f"RSI={latest.get('rsi', 'N/A'):.1f} "
                f"EMA9={latest.get('ema_9', 'N/A')} "
                f"EMA21={latest.get('ema_21', 'N/A')} "
                f"ATR={latest.get('atr', 'N/A')}"
            )

    def __repr__(self):
        return f"<Strategy:{self.name} enabled={self.enabled}>"
