"""
Momentum / Breakout Strategy (v2 — tuned for profitability).

Logic:
- Detects breakout above/below N-candle range
- Trend filter: breakout direction must align with EMA21 slope
- Volume confirmation OR ADX trend strength (either suffices)
- Asymmetric SL/TP: tight TP (1.5x ATR) to lock in breakout gains quickly,
  wider SL (2.0x ATR) to avoid premature stops on volatile breakout candles
"""

import logging
import time
from typing import Optional

import pandas as pd
from strategies.base import BaseStrategy, Signal

logger = logging.getLogger(__name__)


class MomentumStrategy(BaseStrategy):
    """Breakout / momentum strategy for riding large moves."""

    def __init__(self, config: dict):
        super().__init__("momentum", config)
        self.lookback = config.get("breakout_lookback", 10)
        self.vol_surge_mult = config.get("volume_surge_multiplier", 1.3)
        self.atr_multiplier_sl = config.get("atr_multiplier_sl", 2.0)
        self.atr_multiplier_tp = config.get("atr_multiplier_tp", 3.0)
        self.min_rr = config.get("min_rr_ratio", 1.0)
        self.adx_min = config.get("adx_min", 15)
        self.min_confidence = config.get("min_confidence", 0.15)

    def analyze(self, df: pd.DataFrame, symbol: str,
                current_price: float) -> Optional[Signal]:
        if not self.enabled:
            return None

        if len(df) < self.lookback + 10:
            return None

        candle_idx = len(df)
        if self.is_on_cooldown_candles(candle_idx):
            return None

        latest = df.iloc[-1]
        prev = df.iloc[-2]
        atr = latest.get("atr")
        vol_sma = latest.get("vol_sma_20", 0)
        current_vol = latest.get("volume", 0)
        ema_slow = latest.get("ema_21")
        prev_ema_slow = prev.get("ema_21")

        if any(v is None or pd.isna(v) for v in [atr, ema_slow, prev_ema_slow]) or atr <= 0:
            return None

        # Volume check (permissive)
        volume_ok = True
        if vol_sma and not pd.isna(vol_sma) and vol_sma > 0:
            volume_ok = current_vol >= vol_sma * self.vol_surge_mult

        # ADX trend filter
        adx_val = latest.get("ADX_14", 0)
        if pd.isna(adx_val):
            adx_val = 0
        trend_ok = adx_val >= self.adx_min

        # Need at least one confirmation
        if not volume_ok and not trend_ok:
            self.track_no_signal(df)
            return None

        # Price breakout detection
        lookback_window = df.iloc[-(self.lookback + 1):-1]
        highest_high = lookback_window["high"].max()
        lowest_low = lookback_window["low"].min()

        # Trend direction from EMA slope
        ema_rising = ema_slow > prev_ema_slow
        ema_falling = ema_slow < prev_ema_slow

        signal = None

        # LONG breakout: close above recent high + EMA rising
        if current_price > highest_high and ema_rising:
            sl = current_price - (atr * self.atr_multiplier_sl)
            tp = current_price + (atr * self.atr_multiplier_tp)

            confidence = self._calc_confidence(
                current_vol, vol_sma, adx_val, volume_ok, trend_ok, True)

            if confidence >= self.min_confidence:
                signal = Signal(
                    symbol=symbol, side="long",
                    entry_price=current_price, stop_loss=sl, take_profit=tp,
                    strategy_name=self.name, confidence=confidence,
                    metadata={
                        "breakout_high": highest_high,
                        "volume_ratio": current_vol / vol_sma if vol_sma and vol_sma > 0 else 0,
                        "adx": adx_val,
                    },
                )

        # SHORT breakout: close below recent low + EMA falling
        elif current_price < lowest_low and ema_falling:
            sl = current_price + (atr * self.atr_multiplier_sl)
            tp = current_price - (atr * self.atr_multiplier_tp)

            confidence = self._calc_confidence(
                current_vol, vol_sma, adx_val, volume_ok, trend_ok, True)

            if confidence >= self.min_confidence:
                signal = Signal(
                    symbol=symbol, side="short",
                    entry_price=current_price, stop_loss=sl, take_profit=tp,
                    strategy_name=self.name, confidence=confidence,
                    metadata={
                        "breakout_low": lowest_low,
                        "volume_ratio": current_vol / vol_sma if vol_sma and vol_sma > 0 else 0,
                        "adx": adx_val,
                    },
                )

        if signal:
            self.record_signal(time.time(), candle_idx)
        else:
            self.track_no_signal(df)

        return signal

    def _calc_confidence(self, vol: float, vol_sma: float,
                         adx: float, vol_ok: bool, trend_ok: bool,
                         ema_aligned: bool) -> float:
        score = 0.15  # Base score for any breakout

        if vol_ok and vol_sma and vol_sma > 0:
            vol_ratio = vol / vol_sma
            if vol_ratio >= 2.0:
                score += 0.25
            elif vol_ratio >= 1.3:
                score += 0.15

        if adx > 25:
            score += 0.2
        elif trend_ok:
            score += 0.1

        if ema_aligned:
            score += 0.15

        return min(score, 1.0)
