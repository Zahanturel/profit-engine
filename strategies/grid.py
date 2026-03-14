"""
Grid Trading Strategy.

Logic:
- Places buy and sell limit orders at evenly-spaced price levels
- Profits from price oscillation in ranging markets
- Best when market is choppy / sideways
- Each grid level has a small order, capturing small gains repeatedly
"""

import logging
import time
from typing import Optional
from dataclasses import dataclass

import pandas as pd
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


@dataclass
class GridLevel:
    price: float
    side: str  # "buy" or "sell"
    filled: bool = False
    order_id: str = ""


class GridStrategy(BaseStrategy):
    """Grid trading bot for ranging/sideways markets."""

    def __init__(self, config: dict):
        super().__init__("grid", config)
        self.grid_levels_count = config.get("grid_levels", 10)
        self.grid_spacing_pct = config.get("grid_spacing_pct", 0.5) / 100
        self.order_size_pct = config.get("order_size_pct", 10.0) / 100
        self.grid: list[GridLevel] = []
        self._initialized = False

    def initialize_grid(self, current_price: float):
        """Build the grid around the current price."""
        self.grid = []
        half = self.grid_levels_count // 2

        for i in range(-half, half + 1):
            if i == 0:
                continue
            level_price = current_price * (1 + i * self.grid_spacing_pct)
            side = "buy" if i < 0 else "sell"
            self.grid.append(GridLevel(price=round(level_price, 2), side=side))

        self._initialized = True
        logger.info(f"Grid initialized: {len(self.grid)} levels around {current_price}")

    def analyze(self, df: pd.DataFrame, symbol: str,
                current_price: float) -> Optional[Signal]:
        """
        Grid strategy doesn't emit traditional signals — it manages a grid.
        For simplicity in this architecture, it emits a signal when price
        crosses a grid level.
        """
        if not self.enabled:
            return None

        if not self._initialized:
            self.initialize_grid(current_price)
            return None

        candle_idx = len(df)
        if self.is_on_cooldown_candles(candle_idx):
            return None

        for level in self.grid:
            if level.filled:
                continue

            if level.side == "buy" and current_price <= level.price:
                level.filled = True
                atr = df.iloc[-1].get("atr", current_price * 0.005)
                if pd.isna(atr) or atr <= 0:
                    atr = current_price * 0.005

                self.record_signal(time.time(), candle_idx)
                return Signal(
                    symbol=symbol,
                    side="long",
                    entry_price=current_price,
                    stop_loss=current_price - atr * 2,
                    take_profit=current_price + (current_price * self.grid_spacing_pct),
                    strategy_name=self.name,
                    confidence=0.5,
                    metadata={"grid_level": level.price, "type": "grid_buy"},
                )

            elif level.side == "sell" and current_price >= level.price:
                level.filled = True
                atr = df.iloc[-1].get("atr", current_price * 0.005)
                if pd.isna(atr) or atr <= 0:
                    atr = current_price * 0.005

                self.record_signal(time.time(), candle_idx)
                return Signal(
                    symbol=symbol,
                    side="short",
                    entry_price=current_price,
                    stop_loss=current_price + atr * 2,
                    take_profit=current_price - (current_price * self.grid_spacing_pct),
                    strategy_name=self.name,
                    confidence=0.5,
                    metadata={"grid_level": level.price, "type": "grid_sell"},
                )

        return None

    def reset_grid(self, current_price: float):
        """Reset grid (call when market regime changes)."""
        self.initialize_grid(current_price)
