"""
Health monitor: watches system health, auto-restarts on failures,
and alerts on critical issues.
"""

import logging
import time
import os
import sys
from datetime import datetime, timezone

from core.exchange import ExchangeClient
from core.database import Database
from core.alerts import TelegramAlerter

logger = logging.getLogger(__name__)


class HealthMonitor:
    """Monitors bot health and handles crash recovery."""

    def __init__(self, exchange: ExchangeClient, db: Database,
                 alerter: TelegramAlerter):
        self.exchange = exchange
        self.db = db
        self.alerter = alerter
        self.last_heartbeat = time.time()
        self.consecutive_failures = 0
        self.max_failures = 5

    def heartbeat(self):
        """Call every cycle to confirm the bot is alive."""
        self.last_heartbeat = time.time()
        self.consecutive_failures = 0

    def check_exchange_connection(self) -> bool:
        """Verify exchange API is reachable."""
        try:
            connected = self.exchange.is_connected()
            if not connected:
                self.consecutive_failures += 1
                logger.warning(f"Exchange disconnected (failure #{self.consecutive_failures})")
                if self.consecutive_failures >= self.max_failures:
                    self.alerter.alert_critical(
                        "Exchange Connection Lost",
                        f"Failed {self.consecutive_failures} consecutive times. "
                        f"Bot may need manual restart."
                    )
            else:
                self.consecutive_failures = 0
            return connected
        except Exception as e:
            self.consecutive_failures += 1
            logger.error(f"Health check error: {e}")
            return False

    def check_balance_sanity(self, balance: float, principal: float) -> bool:
        """Verify balance hasn't gone to zero (exchange-side issue)."""
        if balance <= 0:
            self.alerter.alert_critical(
                "ZERO BALANCE DETECTED",
                f"Balance is ${balance:.2f}. Possible liquidation or API error."
            )
            return False
        return True

    def get_uptime_seconds(self) -> float:
        start = self.db.get_state("bot_start_time")
        if start:
            return time.time() - float(start)
        return 0.0

    def record_start(self):
        self.db.set_state("bot_start_time", str(time.time()))
        self.db.log_audit("health", "bot_started", f"PID: {os.getpid()}")

    def record_stop(self, reason: str = "normal"):
        self.db.log_audit("health", "bot_stopped", reason)

    def should_restart(self) -> bool:
        """Determine if the bot should attempt a restart."""
        if self.consecutive_failures >= self.max_failures:
            return True
        if time.time() - self.last_heartbeat > 300:  # 5 min no heartbeat
            return True
        return False

    def get_status(self) -> dict:
        return {
            "last_heartbeat": datetime.fromtimestamp(
                self.last_heartbeat, tz=timezone.utc
            ).isoformat(),
            "consecutive_failures": self.consecutive_failures,
            "uptime_seconds": self.get_uptime_seconds(),
            "pid": os.getpid(),
        }
