"""
Order executor: places, manages, and closes trades via the exchange API.
Bridges signals from strategies to actual exchange orders.

In paper mode the exchange layer returns simulated fill responses,
so this module works identically in both live and paper modes.
The only paper-specific logic is adjusting the simulated balance
on the exchange client after each trade close.
"""

import logging
from datetime import datetime, timezone

from core.exchange import ExchangeClient
from core.database import Database
from core.risk_manager import RiskManager
from core.portfolio import Portfolio, Position
from utils.constants import LONG, SHORT

logger = logging.getLogger(__name__)


class Executor:

    def __init__(self, exchange: ExchangeClient, db: Database,
                 risk_manager: RiskManager, portfolio: Portfolio):
        self.exchange = exchange
        self.db = db
        self.risk = risk_manager
        self.portfolio = portfolio

    def open_position(self, symbol: str, side: str, strategy: str,
                      entry_price: float, stop_loss: float,
                      take_profit: float) -> bool:
        """Open a new position with full risk checks."""
        can, reason = self.risk.can_trade(self.portfolio.open_position_count())
        if not can:
            logger.warning(f"Trade blocked by risk manager: {reason}")
            self.db.log_audit("executor", "trade_blocked", reason, self.risk.state.balance_usd)
            return False

        if self.portfolio.has_position(symbol):
            logger.warning(f"Already have open position on {symbol}")
            return False

        if side == LONG:
            stop_distance_pct = abs(entry_price - stop_loss) / entry_price
        else:
            stop_distance_pct = abs(stop_loss - entry_price) / entry_price

        position_size_usd = self.risk.get_position_size_usd(stop_distance_pct)
        leverage = self.risk.get_leverage(symbol)

        quantity = position_size_usd / entry_price
        min_qty = self.exchange.get_min_order_size(symbol)
        amt_precision = self.exchange.get_amount_precision(symbol)
        quantity = round(max(quantity, min_qty), amt_precision)

        try:
            self.exchange.set_leverage(symbol, leverage)

            order = self.exchange.place_market_order(
                symbol=symbol,
                side="buy" if side == LONG else "sell",
                amount=quantity,
            )

            actual_price = float(order.get("average", entry_price))
            fee_cost = float(order.get("fee", {}).get("cost", 0))

            trade = self.db.record_trade(
                symbol=symbol, side=side, strategy=strategy,
                entry_price=actual_price, quantity=quantity,
                leverage=leverage, stop_loss=stop_loss,
                take_profit=take_profit, fee_usd=fee_cost,
                status="open",
            )

            self.portfolio.add_position(Position(
                symbol=symbol, side=side,
                entry_price=actual_price, quantity=quantity,
                leverage=leverage, stop_loss=stop_loss,
                take_profit=take_profit, strategy=strategy,
                trade_id=trade.id,
            ))

            mode_tag = "[PAPER] " if self.exchange.paper_mode else ""
            self.db.log_audit(
                "executor", f"{mode_tag}position_opened",
                f"{side} {quantity} {symbol} @ {actual_price} "
                f"(SL: {stop_loss}, TP: {take_profit}, Lev: {leverage}x)",
                self.risk.state.balance_usd,
            )
            return True

        except Exception as e:
            logger.error(f"Failed to open position on {symbol}: {e}")
            self.db.log_audit("executor", "order_failed", str(e), self.risk.state.balance_usd)
            return False

    def close_position(self, symbol: str, reason: str,
                       current_price: float = None) -> bool:
        """Close an existing position."""
        pos = self.portfolio.positions.get(symbol)
        if pos is None:
            logger.warning(f"No open position on {symbol} to close")
            return False

        try:
            close_side = "sell" if pos.side == LONG else "buy"
            order = self.exchange.place_market_order(
                symbol=symbol, side=close_side, amount=pos.quantity,
            )

            actual_exit = float(order.get("average", current_price or pos.entry_price))
            fee_cost = float(order.get("fee", {}).get("cost", 0))

            if pos.side == LONG:
                pnl_pct = (actual_exit - pos.entry_price) / pos.entry_price
            else:
                pnl_pct = (pos.entry_price - actual_exit) / pos.entry_price

            pnl_usd = pnl_pct * pos.quantity * pos.entry_price * pos.leverage
            pnl_usd -= fee_cost

            duration = int((datetime.now(timezone.utc) - pos.opened_at).total_seconds())

            self.db.close_trade(
                trade_id=pos.trade_id, exit_price=actual_exit,
                pnl_usd=pnl_usd, pnl_pct=pnl_pct * 100,
                fee_usd=fee_cost, close_reason=reason,
                duration_seconds=duration,
            )

            self.risk.record_trade_result(pnl_usd, pnl_usd > 0)

            # In paper mode, adjust the simulated balance
            if self.exchange.paper_mode:
                self.exchange.adjust_paper_balance(pnl_usd)

            self.portfolio.remove_position(symbol)

            mode_tag = "[PAPER] " if self.exchange.paper_mode else ""
            self.db.log_audit(
                "executor", f"{mode_tag}position_closed",
                f"{pos.side} {symbol} @ {actual_exit} | PnL: ${pnl_usd:.4f} "
                f"({pnl_pct*100:.2f}%) | Reason: {reason}",
                self.risk.state.balance_usd,
            )

            logger.info(f"{mode_tag}Closed {symbol}: PnL ${pnl_usd:.4f} ({reason})")
            return True

        except Exception as e:
            logger.error(f"Failed to close position on {symbol}: {e}")
            self.db.log_audit("executor", "close_failed", str(e), self.risk.state.balance_usd)
            return False

    def close_all_positions(self, reason: str = "emergency"):
        logger.warning(f"CLOSING ALL POSITIONS: {reason}")
        for symbol in list(self.portfolio.positions.keys()):
            self.close_position(symbol, reason)

    def check_and_close_sl_tp(self, prices: dict[str, float]):
        to_close = self.portfolio.check_stop_loss_take_profit(prices)
        for item in to_close:
            self.close_position(item["symbol"], item["reason"], item["price"])
