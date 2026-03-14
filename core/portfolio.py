"""
Portfolio tracker: P&L, open positions, balance history.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from core.exchange import ExchangeClient
from core.database import Database

logger = logging.getLogger(__name__)


@dataclass
class Position:
    symbol: str
    side: str
    entry_price: float
    quantity: float
    leverage: int
    stop_loss: float
    take_profit: float
    strategy: str
    trade_id: int
    opened_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    unrealized_pnl: float = 0.0


class Portfolio:
    """Tracks all open positions and account balance."""

    def __init__(self, exchange: ExchangeClient, db: Database):
        self.exchange = exchange
        self.db = db
        self.positions: dict[str, Position] = {}
        self._balance_usd: float = 0.0
        self._starting_balance: float = 0.0

    def sync_balance(self) -> float:
        """Fetch latest balance from exchange."""
        self._balance_usd = self.exchange.get_total_balance_usd()
        return self._balance_usd

    @property
    def balance_usd(self) -> float:
        return self._balance_usd

    @property
    def starting_balance(self) -> float:
        return self._starting_balance

    @starting_balance.setter
    def starting_balance(self, value: float):
        self._starting_balance = value

    def add_position(self, pos: Position):
        self.positions[pos.symbol] = pos
        logger.info(f"Position opened: {pos.side} {pos.quantity} {pos.symbol} "
                     f"@ {pos.entry_price} (SL: {pos.stop_loss}, TP: {pos.take_profit})")

    def remove_position(self, symbol: str) -> Position | None:
        pos = self.positions.pop(symbol, None)
        if pos:
            logger.info(f"Position removed: {symbol}")
        return pos

    def has_position(self, symbol: str) -> bool:
        return symbol in self.positions

    def open_position_count(self) -> int:
        return len(self.positions)

    def update_unrealized_pnl(self, prices: dict[str, float]):
        """Update unrealized PnL for all open positions given current prices."""
        for symbol, pos in self.positions.items():
            current_price = prices.get(symbol, pos.entry_price)
            if pos.side == "long":
                pnl = (current_price - pos.entry_price) / pos.entry_price
            else:
                pnl = (pos.entry_price - current_price) / pos.entry_price
            pos.unrealized_pnl = pnl * pos.quantity * pos.entry_price * pos.leverage

    def check_stop_loss_take_profit(self, prices: dict[str, float]) -> list[dict]:
        """
        Check all positions against their SL/TP.
        Returns list of positions that need to be closed.
        """
        to_close = []
        for symbol, pos in list(self.positions.items()):
            price = prices.get(symbol)
            if price is None:
                continue

            if pos.side == "long":
                if price <= pos.stop_loss:
                    to_close.append({"symbol": symbol, "reason": "sl", "price": price})
                elif price >= pos.take_profit:
                    to_close.append({"symbol": symbol, "reason": "tp", "price": price})
            else:  # short
                if price >= pos.stop_loss:
                    to_close.append({"symbol": symbol, "reason": "sl", "price": price})
                elif price <= pos.take_profit:
                    to_close.append({"symbol": symbol, "reason": "tp", "price": price})

        return to_close

    def get_daily_pnl(self) -> float:
        if self._starting_balance == 0:
            return 0.0
        return self._balance_usd - self._starting_balance

    def get_daily_pnl_pct(self) -> float:
        if self._starting_balance == 0:
            return 0.0
        return ((self._balance_usd - self._starting_balance) / self._starting_balance) * 100

    def get_all_positions_summary(self) -> list[dict]:
        summaries = []
        for symbol, pos in self.positions.items():
            summaries.append({
                "symbol": symbol,
                "side": pos.side,
                "entry": pos.entry_price,
                "qty": pos.quantity,
                "leverage": pos.leverage,
                "sl": pos.stop_loss,
                "tp": pos.take_profit,
                "strategy": pos.strategy,
                "unrealized_pnl": pos.unrealized_pnl,
            })
        return summaries
