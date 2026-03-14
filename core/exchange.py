"""
Exchange connection layer using ccxt.

In PAPER mode:
  - Connects to the LIVE exchange for real market data (prices, candles, tickers)
  - All order functions (place/cancel) are SIMULATED locally
  - Balance is tracked in-memory, starting from configured principal
  - No real money ever moves

In LIVE mode:
  - Everything goes to the real exchange API
"""

import logging
import time
import ccxt
from typing import Optional

logger = logging.getLogger(__name__)


class ExchangeClient:

    def __init__(self, exchange_name: str, api_key: str, api_secret: str,
                 testnet: bool = False, market_type: str = "future",
                 paper_mode: bool = False,
                 paper_balance: float = 12.0):
        self.exchange_name = exchange_name
        self.testnet = testnet
        self.paper_mode = paper_mode
        self._paper_balance = paper_balance
        self._paper_order_id = 0

        exchange_class = getattr(ccxt, exchange_name, None)
        if exchange_class is None:
            raise ValueError(f"Exchange '{exchange_name}' not supported by ccxt")

        config = {
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
            "options": {"defaultType": market_type},
        }

        self.exchange: ccxt.Exchange = exchange_class(config)

        if testnet and not paper_mode:
            self.exchange.set_sandbox_mode(True)
            logger.info(f"Connected to {exchange_name} TESTNET")
        else:
            logger.info(f"Connected to {exchange_name} LIVE"
                        f"{' (PAPER mode — orders simulated)' if paper_mode else ''}")

        self.exchange.load_markets()
        logger.info(f"Loaded {len(self.exchange.markets)} markets")

    # -----------------------------------------------------------------
    # Account — paper mode returns simulated balance
    # -----------------------------------------------------------------
    def get_balance(self) -> dict:
        if self.paper_mode:
            return {
                "USDT": {
                    "free": self._paper_balance,
                    "used": 0.0,
                    "total": self._paper_balance,
                },
            }
        return self.exchange.fetch_balance()

    def get_usdt_balance(self) -> float:
        balance = self.get_balance()
        return float(balance.get("USDT", {}).get("free", 0.0))

    def get_total_balance_usd(self) -> float:
        balance = self.get_balance()
        return float(balance.get("USDT", {}).get("total", 0.0))

    def adjust_paper_balance(self, delta: float):
        """Add or subtract from the simulated paper balance."""
        self._paper_balance += delta
        logger.info(f"[PAPER] Balance adjusted by {delta:+.4f} -> ${self._paper_balance:.4f}")

    # -----------------------------------------------------------------
    # Market Data — always uses real exchange API (even in paper mode)
    # -----------------------------------------------------------------
    def fetch_ohlcv(self, symbol: str, timeframe: str = "5m",
                    limit: int = 100) -> list:
        return self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)

    def fetch_ticker(self, symbol: str) -> dict:
        return self.exchange.fetch_ticker(symbol)

    def fetch_order_book(self, symbol: str, limit: int = 20) -> dict:
        return self.exchange.fetch_order_book(symbol, limit)

    def fetch_funding_rate(self, symbol: str) -> Optional[dict]:
        try:
            return self.exchange.fetch_funding_rate(symbol)
        except Exception as e:
            logger.warning(f"Could not fetch funding rate for {symbol}: {e}")
            return None

    # -----------------------------------------------------------------
    # Orders — paper mode simulates fills at current price
    # -----------------------------------------------------------------
    def place_market_order(self, symbol: str, side: str, amount: float,
                           params: dict = None) -> dict:
        if self.paper_mode:
            return self._simulate_market_order(symbol, side, amount)

        params = params or {}
        logger.info(f"MARKET {side.upper()} {amount} {symbol}")
        return self.exchange.create_order(symbol, "market", side, amount, params=params)

    def place_limit_order(self, symbol: str, side: str, amount: float,
                          price: float, params: dict = None) -> dict:
        if self.paper_mode:
            return self._simulate_market_order(symbol, side, amount, price)

        params = params or {}
        logger.info(f"LIMIT {side.upper()} {amount} {symbol} @ {price}")
        return self.exchange.create_order(symbol, "limit", side, amount, price, params=params)

    def cancel_order(self, order_id: str, symbol: str) -> dict:
        if self.paper_mode:
            logger.info(f"[PAPER] Cancel order {order_id} on {symbol} (no-op)")
            return {"id": order_id, "status": "canceled"}

        logger.info(f"Cancelling order {order_id} on {symbol}")
        return self.exchange.cancel_order(order_id, symbol)

    def cancel_all_orders(self, symbol: str = None) -> list:
        if self.paper_mode:
            logger.info(f"[PAPER] Cancel all orders for {symbol or 'all'} (no-op)")
            return []

        logger.info(f"Cancelling all orders for {symbol or 'all symbols'}")
        return self.exchange.cancel_all_orders(symbol)

    def fetch_open_orders(self, symbol: str = None) -> list:
        if self.paper_mode:
            return []
        return self.exchange.fetch_open_orders(symbol)

    def fetch_positions(self, symbols: list[str] = None) -> list:
        if self.paper_mode:
            return []
        return self.exchange.fetch_positions(symbols)

    # -----------------------------------------------------------------
    # Leverage — paper mode is a no-op
    # -----------------------------------------------------------------
    def set_leverage(self, symbol: str, leverage: int) -> None:
        if self.paper_mode:
            logger.info(f"[PAPER] Set leverage {leverage}x on {symbol}")
            return

        try:
            self.exchange.set_leverage(leverage, symbol)
            logger.info(f"Set leverage {leverage}x on {symbol}")
        except Exception as e:
            logger.warning(f"Could not set leverage on {symbol}: {e}")

    # -----------------------------------------------------------------
    # Utilities
    # -----------------------------------------------------------------
    def get_min_order_size(self, symbol: str) -> float:
        market = self.exchange.market(symbol)
        return market.get("limits", {}).get("amount", {}).get("min", 0.001)

    def get_price_precision(self, symbol: str) -> int:
        market = self.exchange.market(symbol)
        return market.get("precision", {}).get("price", 2)

    def get_amount_precision(self, symbol: str) -> int:
        market = self.exchange.market(symbol)
        return market.get("precision", {}).get("amount", 3)

    def is_connected(self) -> bool:
        try:
            self.exchange.fetch_time()
            return True
        except Exception:
            return False

    # -----------------------------------------------------------------
    # Paper trading internals
    # -----------------------------------------------------------------
    def _simulate_market_order(self, symbol: str, side: str,
                               amount: float,
                               limit_price: float = None) -> dict:
        """Build a fake order response using the current market price."""
        try:
            ticker = self.exchange.fetch_ticker(symbol)
            fill_price = float(ticker.get("last", 0))
        except Exception:
            fill_price = limit_price or 0.0

        if fill_price <= 0 and limit_price:
            fill_price = limit_price

        self._paper_order_id += 1
        cost = amount * fill_price
        fee_rate = 0.0005  # 0.05% taker
        fee_cost = cost * fee_rate

        logger.info(f"[PAPER] {side.upper()} {amount} {symbol} @ {fill_price:.2f} "
                    f"(cost=${cost:.4f}, fee=${fee_cost:.6f})")

        return {
            "id": f"paper-{self._paper_order_id}",
            "symbol": symbol,
            "type": "market",
            "side": side,
            "amount": amount,
            "price": fill_price,
            "average": fill_price,
            "filled": amount,
            "remaining": 0,
            "cost": cost,
            "fee": {"cost": fee_cost, "currency": "USDT"},
            "status": "closed",
            "timestamp": int(time.time() * 1000),
        }
