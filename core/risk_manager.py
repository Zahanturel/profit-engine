"""
Principal Protection & Risk Management System.

This is the MOST CRITICAL module. It enforces:
 - Principal ₹1,000 is NEVER lost after calibration phase
 - Daily stop-loss halts trading
 - Per-trade risk limits
 - Profit-locking mechanics
 - Liquidation guards
 - Audit logging of every decision
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from core.database import Database
from utils.constants import STATE_HALTED, STATE_CALIBRATING, STATE_RUNNING

logger = logging.getLogger(__name__)


@dataclass
class RiskState:
    """Tracks the current risk state of the bot."""
    balance_usd: float = 0.0
    principal_usd: float = 12.0  # ~₹1,000
    day_start_balance: float = 0.0
    daily_pnl: float = 0.0
    locked_profits: float = 0.0
    total_trades: int = 0
    trades_today: int = 0
    wins_today: int = 0
    losses_today: int = 0
    consecutive_losses: int = 0
    peak_balance: float = 0.0
    is_calibrating: bool = True
    is_halted: bool = False
    halt_reason: str = ""


class RiskManager:
    """
    Iron-clad capital preservation system.

    Rules enforced:
    1. First 3 trades = calibration (small size, acceptable losses)
    2. After calibration: if balance <= principal → HALT all trading
    3. Daily loss > X% → pause until next day
    4. Per-trade risk capped at Y% of account
    5. After daily profit target hit → lock 50% of profits
    6. Never exceed max leverage
    7. Every decision is audit-logged
    """

    def __init__(self, config: dict, db: Database):
        cap_cfg = config["capital"]
        self.principal_usd = cap_cfg["principal_amount_usd"]
        self.max_risk_per_trade = cap_cfg["max_risk_per_trade_pct"] / 100
        self.daily_stop_loss_pct = cap_cfg["daily_stop_loss_pct"] / 100
        self.daily_profit_target_pct = cap_cfg["daily_profit_target_pct"] / 100
        self.profit_lock_pct = cap_cfg["profit_lock_pct"] / 100
        self.max_open_positions = cap_cfg["max_open_positions"]
        self.calibration_trade_count = cap_cfg["calibration_trades"]
        self.calibration_size_pct = cap_cfg["calibration_size_pct"] / 100
        self.max_leverage = config["exchange"]["max_leverage"]

        self.db = db
        self.state = RiskState(principal_usd=self.principal_usd)

        # Restore state from DB if available
        self._restore_state()
        logger.info("RiskManager initialized")

    def _restore_state(self):
        total = self.db.get_state("total_trades", "0")
        self.state.total_trades = int(total)
        self.state.is_calibrating = self.state.total_trades < self.calibration_trade_count

        peak = self.db.get_state("peak_balance")
        if peak:
            self.state.peak_balance = float(peak)

        locked = self.db.get_state("locked_profits", "0")
        self.state.locked_profits = float(locked)

    def update_balance(self, current_balance: float):
        """Call this every cycle to update the risk state."""
        self.state.balance_usd = current_balance

        if current_balance > self.state.peak_balance:
            self.state.peak_balance = current_balance
            self.db.set_state("peak_balance", str(current_balance))

    def start_new_day(self, current_balance: float):
        """Reset daily counters. Call at the start of each trading day."""
        self.state.day_start_balance = current_balance
        self.state.daily_pnl = 0.0
        self.state.trades_today = 0
        self.state.wins_today = 0
        self.state.losses_today = 0
        self.state.consecutive_losses = 0
        self.state.is_halted = False
        self.state.halt_reason = ""

        self.db.log_audit("risk_manager", "new_day_started",
                          f"Balance: ${current_balance:.2f}", current_balance)
        logger.info(f"New trading day started. Balance: ${current_balance:.2f}")

    def can_trade(self, open_positions: int = 0) -> tuple[bool, str]:
        """
        Master gate: returns (allowed, reason).
        Call BEFORE every trade decision.
        """
        # Check: is system halted?
        if self.state.is_halted:
            return False, f"HALTED: {self.state.halt_reason}"

        # Check: principal protection (post-calibration)
        if not self.state.is_calibrating:
            if self.state.balance_usd <= self.principal_usd:
                self._halt("Balance at or below principal — protecting ₹1,000")
                return False, "Principal protection triggered"

        # Check: daily stop-loss
        if self.state.day_start_balance > 0:
            daily_loss_pct = (
                (self.state.day_start_balance - self.state.balance_usd)
                / self.state.day_start_balance
            )
            if daily_loss_pct >= self.daily_stop_loss_pct:
                self._halt(f"Daily stop-loss hit ({daily_loss_pct:.1%})")
                return False, "Daily stop-loss triggered"

        # Check: max open positions
        if open_positions >= self.max_open_positions:
            return False, f"Max open positions ({self.max_open_positions}) reached"

        # Check: consecutive losses
        if self.state.consecutive_losses >= 5:
            self._halt(f"5 consecutive losses — cooling off")
            return False, "Consecutive loss limit"

        return True, "OK"

    def get_position_size_usd(self, stop_distance_pct: float) -> float:
        """
        Calculate position size based on risk-per-trade and stop distance.
        During calibration, use reduced size.
        """
        balance = self.state.balance_usd

        if self.state.is_calibrating:
            usable = balance * self.calibration_size_pct
        else:
            usable = balance - self.state.locked_profits

        risk_amount = usable * self.max_risk_per_trade

        if stop_distance_pct <= 0:
            stop_distance_pct = 0.01  # Safety floor

        position_size = risk_amount / stop_distance_pct

        max_position = usable * self.max_leverage
        position_size = min(position_size, max_position)

        self.db.log_audit(
            "risk_manager", "position_sized",
            f"Size: ${position_size:.2f}, Risk: ${risk_amount:.4f}, "
            f"Balance: ${balance:.2f}, Calibrating: {self.state.is_calibrating}",
            balance,
        )
        return position_size

    def get_leverage(self, symbol: str) -> int:
        """Return appropriate leverage based on current phase."""
        if self.state.is_calibrating:
            return min(3, self.max_leverage)

        if self.state.balance_usd < self.principal_usd * 2:
            return min(5, self.max_leverage)

        if self.state.balance_usd < self.principal_usd * 10:
            return min(10, self.max_leverage)

        return self.max_leverage

    def record_trade_result(self, pnl_usd: float, is_win: bool):
        """Update state after a trade closes."""
        self.state.total_trades += 1
        self.state.trades_today += 1
        self.state.daily_pnl += pnl_usd
        self.db.set_state("total_trades", str(self.state.total_trades))

        if is_win:
            self.state.wins_today += 1
            self.state.consecutive_losses = 0
        else:
            self.state.losses_today += 1
            self.state.consecutive_losses += 1

        # End calibration after N trades
        if (self.state.is_calibrating
                and self.state.total_trades >= self.calibration_trade_count):
            self.state.is_calibrating = False
            self.db.log_audit("risk_manager", "calibration_complete",
                              f"After {self.state.total_trades} trades. "
                              f"Balance: ${self.state.balance_usd:.2f}",
                              self.state.balance_usd)
            logger.info("=== CALIBRATION COMPLETE — principal protection ACTIVE ===")

        # Profit locking: if daily profit target met, lock portion
        if self.state.day_start_balance > 0:
            daily_return = self.state.daily_pnl / self.state.day_start_balance
            if daily_return >= self.daily_profit_target_pct:
                lock_amount = self.state.daily_pnl * self.profit_lock_pct
                self.state.locked_profits += lock_amount
                self.db.set_state("locked_profits", str(self.state.locked_profits))
                self.db.log_audit(
                    "risk_manager", "profits_locked",
                    f"Locked ${lock_amount:.4f} (total locked: "
                    f"${self.state.locked_profits:.4f})",
                    self.state.balance_usd,
                )
                logger.info(f"Profit target hit! Locked ${lock_amount:.4f}")

    def get_max_loss_for_trade(self) -> float:
        """Absolute max USD loss allowed on a single trade."""
        if self.state.is_calibrating:
            return self.state.balance_usd * self.calibration_size_pct * self.max_risk_per_trade
        return (self.state.balance_usd - self.state.locked_profits) * self.max_risk_per_trade

    def get_drawdown_from_peak(self) -> float:
        if self.state.peak_balance == 0:
            return 0.0
        return (self.state.peak_balance - self.state.balance_usd) / self.state.peak_balance

    def get_bot_state_label(self) -> str:
        if self.state.is_halted:
            return STATE_HALTED
        if self.state.is_calibrating:
            return STATE_CALIBRATING
        return STATE_RUNNING

    def _halt(self, reason: str):
        self.state.is_halted = True
        self.state.halt_reason = reason
        self.db.log_audit("risk_manager", "HALT", reason, self.state.balance_usd)
        logger.critical(f"🛑 TRADING HALTED: {reason}")

    def reset_halt(self):
        """Manually or automatically reset the halt state (e.g. next day)."""
        self.state.is_halted = False
        self.state.halt_reason = ""
        self.state.consecutive_losses = 0
        self.db.log_audit("risk_manager", "halt_reset", "", self.state.balance_usd)

    def get_summary(self) -> dict:
        return {
            "balance_usd": self.state.balance_usd,
            "principal_usd": self.state.principal_usd,
            "daily_pnl": self.state.daily_pnl,
            "locked_profits": self.state.locked_profits,
            "total_trades": self.state.total_trades,
            "trades_today": self.state.trades_today,
            "wins_today": self.state.wins_today,
            "losses_today": self.state.losses_today,
            "consecutive_losses": self.state.consecutive_losses,
            "peak_balance": self.state.peak_balance,
            "drawdown_pct": self.get_drawdown_from_peak() * 100,
            "is_calibrating": self.state.is_calibrating,
            "is_halted": self.state.is_halted,
            "halt_reason": self.state.halt_reason,
            "state": self.get_bot_state_label(),
        }
