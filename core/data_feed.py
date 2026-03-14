"""
Market data feed: fetches OHLCV candles and converts to pandas DataFrames
with technical indicators pre-calculated.
"""

import logging
import pandas as pd
import pandas_ta as ta
from core.exchange import ExchangeClient

logger = logging.getLogger(__name__)


class DataFeed:
    """Fetches and processes market data for strategy consumption."""

    def __init__(self, exchange: ExchangeClient):
        self.exchange = exchange
        self._cache: dict[str, pd.DataFrame] = {}

    def get_candles(self, symbol: str, timeframe: str = "5m",
                    limit: int = 100, with_indicators: bool = True) -> pd.DataFrame:
        """Fetch OHLCV data and optionally attach technical indicators."""
        raw = self.exchange.fetch_ohlcv(symbol, timeframe, limit)

        df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
        df.set_index("timestamp", inplace=True)

        if with_indicators:
            df = self._attach_indicators(df)

        self._cache[f"{symbol}_{timeframe}"] = df
        return df

    def _attach_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """Attach common technical indicators to the DataFrame."""
        if len(df) < 21:
            logger.warning("Not enough candles for indicators (need >=21)")
            return df

        # EMAs
        df["ema_9"] = ta.ema(df["close"], length=9)
        df["ema_21"] = ta.ema(df["close"], length=21)
        df["ema_50"] = ta.ema(df["close"], length=50) if len(df) >= 50 else None

        # RSI
        df["rsi"] = ta.rsi(df["close"], length=14)

        # ATR for stop-loss / take-profit sizing
        df["atr"] = ta.atr(df["high"], df["low"], df["close"], length=14)

        # MACD
        macd = ta.macd(df["close"], fast=12, slow=26, signal=9)
        if macd is not None:
            df = df.join(macd)

        # Bollinger Bands
        bbands = ta.bbands(df["close"], length=20, std=2.0)
        if bbands is not None:
            df = df.join(bbands)

        # Volume SMA for volume-spike detection
        df["vol_sma_20"] = ta.sma(df["volume"], length=20)

        # ADX for trend strength
        adx = ta.adx(df["high"], df["low"], df["close"], length=14)
        if adx is not None:
            df = df.join(adx)

        df.dropna(inplace=True)
        return df

    def get_ticker(self, symbol: str) -> dict:
        return self.exchange.fetch_ticker(symbol)

    def get_current_price(self, symbol: str) -> float:
        ticker = self.get_ticker(symbol)
        return float(ticker.get("last", 0))

    def get_funding_rate(self, symbol: str) -> float | None:
        info = self.exchange.fetch_funding_rate(symbol)
        if info:
            return float(info.get("fundingRate", 0))
        return None

    def get_cached(self, symbol: str, timeframe: str) -> pd.DataFrame | None:
        return self._cache.get(f"{symbol}_{timeframe}")
