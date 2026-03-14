"""
Crypto Perpetual Futures Scalper Strategy (v4).

Approach: Trend-following pullback strategy.
- Identifies macro trend via EMA50
- Enters on pullbacks to EMA21 (support/resistance) with RSI confirmation
- Uses Bollinger Band touches as additional high-probability entries
- Wide TP (2.5x ATR) to absorb fees on small accounts
- Moderate SL (1.5x ATR)
"""

import logging
import time
from typing import Optional

import pandas as pd
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


class ScalperStrategy(BaseStrategy):

    def __init__(self, config: dict):
        super().__init__("scalper", config)
        self.rsi_overbought = config.get("rsi_overbought", 55)
        self.rsi_oversold = config.get("rsi_oversold", 45)
        self.atr_multiplier_sl = config.get("atr_multiplier_sl", 1.5)
        self.atr_multiplier_tp = config.get("atr_multiplier_tp", 2.0)
        self.min_confidence = config.get("min_confidence", 0.2)

    def analyze(self, df: pd.DataFrame, symbol: str,
                current_price: float) -> Optional[Signal]:
        if not self.enabled or len(df) < 52:
            return None

        candle_idx = len(df)
        if self.is_on_cooldown_candles(candle_idx):
            return None

        c = df.iloc[-1]  # current candle
        p = df.iloc[-2]  # previous candle

        rsi = c.get("rsi")
        ema9 = c.get("ema_9")
        ema21 = c.get("ema_21")
        ema50 = c.get("ema_50")
        atr = c.get("atr")
        p_rsi = p.get("rsi")

        required = [rsi, ema9, ema21, ema50, atr, p_rsi]
        if any(v is None or pd.isna(v) for v in required) or atr <= 0:
            return None

        # Bollinger Band levels
        bb_lower = c.get("BBL_20_2.0")
        bb_upper = c.get("BBU_20_2.0")
        bb_mid = c.get("BBM_20_2.0")
        has_bb = all(v is not None and not pd.isna(v)
                     for v in [bb_lower, bb_upper, bb_mid])

        # Trend determination
        uptrend = ema21 > ema50 and current_price > ema50
        downtrend = ema21 < ema50 and current_price < ema50

        signal = None

        # ==========================================================
        # LONG — uptrend pullback entries
        # ==========================================================
        if uptrend:
            score = 0

            # Pullback to EMA21 zone (within 0.3% of EMA21)
            dist_to_ema21 = (current_price - ema21) / ema21
            if -0.003 < dist_to_ema21 < 0.003:
                score += 2

            # RSI dipped below 50 and now recovering (pullback confirmed)
            if p_rsi < 50 and rsi >= 45:
                score += 1
            if rsi < self.rsi_oversold:
                score += 1

            # Bollinger Band lower touch in uptrend (strong buy signal)
            if has_bb and current_price <= bb_lower * 1.003:
                score += 2

            # EMA9 > EMA21 (fast trend intact)
            if ema9 > ema21:
                score += 1

            # Candle is green (close > open) after pullback
            c_open = c.get("open", current_price)
            if not pd.isna(c_open) and current_price > c_open:
                score += 1

            if score >= 4:
                sl = current_price - (atr * self.atr_multiplier_sl)
                tp = current_price + (atr * self.atr_multiplier_tp)
                confidence = min(score / 7.0, 1.0)

                signal = Signal(
                    symbol=symbol, side="long",
                    entry_price=current_price, stop_loss=sl, take_profit=tp,
                    strategy_name=self.name, confidence=confidence,
                    metadata={"rsi": rsi, "atr": atr, "score": score,
                              "trend": "up", "dist_ema21": dist_to_ema21},
                )

        # ==========================================================
        # SHORT — downtrend pullback entries
        # ==========================================================
        elif downtrend:
            score = 0

            # Pullback to EMA21 zone (within 0.3%)
            dist_to_ema21 = (ema21 - current_price) / ema21
            if -0.003 < dist_to_ema21 < 0.003:
                score += 2

            # RSI rose above 50 and now dropping (pullback confirmed)
            if p_rsi > 50 and rsi <= 55:
                score += 1
            if rsi > self.rsi_overbought:
                score += 1

            # Bollinger Band upper touch in downtrend (strong sell signal)
            if has_bb and current_price >= bb_upper * 0.997:
                score += 2

            # EMA9 < EMA21 (fast trend intact)
            if ema9 < ema21:
                score += 1

            # Candle is red (close < open) after pullback
            c_open = c.get("open", current_price)
            if not pd.isna(c_open) and current_price < c_open:
                score += 1

            if score >= 4:
                sl = current_price + (atr * self.atr_multiplier_sl)
                tp = current_price - (atr * self.atr_multiplier_tp)
                confidence = min(score / 7.0, 1.0)

                signal = Signal(
                    symbol=symbol, side="short",
                    entry_price=current_price, stop_loss=sl, take_profit=tp,
                    strategy_name=self.name, confidence=confidence,
                    metadata={"rsi": rsi, "atr": atr, "score": score,
                              "trend": "down", "dist_ema21": dist_to_ema21},
                )

        if signal:
            self.record_signal(time.time(), candle_idx)
        else:
            self.track_no_signal(df)

        return signal
