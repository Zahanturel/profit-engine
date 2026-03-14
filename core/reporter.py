"""
Daily report generator: compiles performance summary and sends via Telegram.
"""

import logging
from datetime import datetime
from tabulate import tabulate

from core.database import Database
from core.risk_manager import RiskManager
from core.portfolio import Portfolio
from core.alerts import TelegramAlerter
from utils.helpers import format_inr, usd_to_inr, now_ist

logger = logging.getLogger(__name__)


class Reporter:
    """Generates daily performance reports."""

    def __init__(self, db: Database, risk_manager: RiskManager,
                 portfolio: Portfolio, alerter: TelegramAlerter,
                 usd_inr_rate: float = 83.0):
        self.db = db
        self.risk = risk_manager
        self.portfolio = portfolio
        self.alerter = alerter
        self.rate = usd_inr_rate

    def generate_daily_report(self) -> str:
        """Generate a complete daily performance report string."""
        summary = self.risk.get_summary()
        balance_usd = summary["balance_usd"]
        balance_inr = usd_to_inr(balance_usd, self.rate)

        trades_today = self.db.get_trades_today()
        wins = sum(1 for t in trades_today if t.pnl_usd > 0)
        losses = sum(1 for t in trades_today if t.pnl_usd <= 0 and t.status == "closed")
        total_pnl = sum(t.pnl_usd for t in trades_today if t.status == "closed")
        total_fees = sum(t.fee_usd for t in trades_today if t.status == "closed")

        best_trade = max((t.pnl_usd for t in trades_today if t.status == "closed"), default=0)
        worst_trade = min((t.pnl_usd for t in trades_today if t.status == "closed"), default=0)

        pnl_inr = usd_to_inr(total_pnl, self.rate)
        start_bal = summary.get("daily_pnl", 0)

        # Projection
        if balance_usd > 0 and total_pnl != 0:
            daily_rate = total_pnl / balance_usd
            proj_7d = balance_usd * ((1 + daily_rate) ** 7)
            proj_30d = balance_usd * ((1 + daily_rate) ** 30)
            proj_90d = balance_usd * ((1 + daily_rate) ** 90)
        else:
            proj_7d = proj_30d = proj_90d = balance_usd

        date_str = now_ist().strftime("%Y-%m-%d")
        time_str = now_ist().strftime("%H:%M IST")

        report_lines = [
            f"Date: {date_str} | {time_str}",
            f"{'='*40}",
            f"",
            f"BALANCE",
            f"  USD:  ${balance_usd:.2f}",
            f"  INR:  {format_inr(balance_inr)}",
            f"",
            f"TODAY'S PERFORMANCE",
            f"  Trades:  {len([t for t in trades_today if t.status == 'closed'])} "
            f"(W:{wins} / L:{losses})",
            f"  PnL:     ${total_pnl:.4f} ({format_inr(pnl_inr)})",
            f"  Fees:    ${total_fees:.4f}",
            f"  Best:    ${best_trade:.4f}",
            f"  Worst:   ${worst_trade:.4f}",
            f"",
            f"RISK STATUS",
            f"  State:       {summary['state']}",
            f"  Drawdown:    {summary['drawdown_pct']:.1f}%",
            f"  Peak:        ${summary['peak_balance']:.2f}",
            f"  Locked:      ${summary['locked_profits']:.4f}",
            f"  Calibrating: {'Yes' if summary['is_calibrating'] else 'No'}",
            f"  Halted:      {'Yes' if summary['is_halted'] else 'No'}",
            f"",
            f"PROJECTIONS (at today's rate)",
            f"  7-day:   ${proj_7d:.2f} ({format_inr(usd_to_inr(proj_7d, self.rate))})",
            f"  30-day:  ${proj_30d:.2f} ({format_inr(usd_to_inr(proj_30d, self.rate))})",
            f"  90-day:  ${proj_90d:.2f} ({format_inr(usd_to_inr(proj_90d, self.rate))})",
            f"",
            f"TOTAL STATS",
            f"  Total trades: {summary['total_trades']}",
            f"  From ₹1,000:  {((balance_inr - 1000) / 1000 * 100):.1f}% growth",
        ]

        report = "\n".join(report_lines)

        # Save snapshot
        self.db.save_daily_snapshot(
            date=date_str,
            starting_balance_usd=self.portfolio.starting_balance,
            ending_balance_usd=balance_usd,
            trades_taken=len(trades_today),
            wins=wins,
            losses=losses,
            total_pnl_usd=total_pnl,
            best_trade_pnl=best_trade,
            worst_trade_pnl=worst_trade,
            max_drawdown_pct=summary["drawdown_pct"],
            fees_paid_usd=total_fees,
        )

        return report

    def send_daily_report(self):
        """Generate and send the daily report via Telegram."""
        report = self.generate_daily_report()
        self.alerter.alert_daily_report(report)
        logger.info("Daily report sent")
        return report
