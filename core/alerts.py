"""
Telegram alert system for trade notifications, daily reports, and critical alerts.
"""

import logging
import asyncio
from datetime import datetime

logger = logging.getLogger(__name__)


class TelegramAlerter:
    """Sends alerts and reports via Telegram bot."""

    def __init__(self, bot_token: str, chat_id: str, enabled: bool = True):
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.enabled = enabled
        self._bot = None

        if enabled and bot_token and chat_id:
            try:
                from telegram import Bot
                self._bot = Bot(token=bot_token)
                logger.info("Telegram alerter initialized")
            except ImportError:
                logger.warning("python-telegram-bot not installed, alerts disabled")
                self.enabled = False
            except Exception as e:
                logger.warning(f"Telegram init failed: {e}")
                self.enabled = False
        else:
            self.enabled = False
            logger.info("Telegram alerts disabled (missing token/chat_id)")

    def send(self, message: str, parse_mode: str = "HTML"):
        """Send a message synchronously."""
        if not self.enabled:
            logger.info(f"[ALERT-DISABLED] {message}")
            return

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.ensure_future(self._send_async(message, parse_mode))
            else:
                loop.run_until_complete(self._send_async(message, parse_mode))
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self._send_async(message, parse_mode))

    async def _send_async(self, message: str, parse_mode: str):
        try:
            await self._bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode=parse_mode,
            )
        except Exception as e:
            logger.error(f"Telegram send failed: {e}")

    # --- Pre-built alert templates ---
    def alert_trade_opened(self, symbol: str, side: str, price: float,
                           qty: float, leverage: int, strategy: str):
        msg = (
            f"<b>NEW TRADE OPENED</b>\n"
            f"Symbol: <code>{symbol}</code>\n"
            f"Side: <b>{side.upper()}</b>\n"
            f"Price: <code>{price}</code>\n"
            f"Qty: <code>{qty}</code>\n"
            f"Leverage: <code>{leverage}x</code>\n"
            f"Strategy: {strategy}"
        )
        self.send(msg)

    def alert_trade_closed(self, symbol: str, side: str, pnl: float,
                           pnl_pct: float, reason: str):
        emoji = "+" if pnl >= 0 else ""
        msg = (
            f"<b>TRADE CLOSED</b>\n"
            f"Symbol: <code>{symbol}</code> ({side})\n"
            f"PnL: <code>{emoji}${pnl:.4f} ({pnl_pct:.2f}%)</code>\n"
            f"Reason: {reason}"
        )
        self.send(msg)

    def alert_critical(self, title: str, details: str):
        msg = (
            f"<b>CRITICAL ALERT</b>\n"
            f"<b>{title}</b>\n"
            f"{details}\n"
            f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        self.send(msg)

    def alert_daily_report(self, report: str):
        self.send(f"<b>DAILY REPORT</b>\n\n<pre>{report}</pre>")

    def alert_system_start(self, balance: float, state: str):
        msg = (
            f"<b>BOT STARTED</b>\n"
            f"Balance: <code>${balance:.2f}</code>\n"
            f"State: {state}"
        )
        self.send(msg)

    def alert_halt(self, reason: str, balance: float):
        msg = (
            f"<b>TRADING HALTED</b>\n"
            f"Reason: {reason}\n"
            f"Balance: <code>${balance:.2f}</code>"
        )
        self.send(msg)
