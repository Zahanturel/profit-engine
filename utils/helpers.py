"""
Utility helper functions used across the bot.
"""

import logging
import time
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    return datetime.now(IST)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def timestamp_ms() -> int:
    return int(time.time() * 1000)


def format_inr(amount: float) -> str:
    """Format a number in Indian currency style (Rs.1,00,000)."""
    if amount < 0:
        return f"-Rs.{format_inr_raw(abs(amount))}"
    return f"Rs.{format_inr_raw(amount)}"


def format_inr_raw(n: float) -> str:
    s = f"{n:,.2f}"
    parts = s.split(".")
    integer_part = parts[0].replace(",", "")
    decimal_part = parts[1]

    if len(integer_part) <= 3:
        return f"{integer_part}.{decimal_part}"

    last_three = integer_part[-3:]
    remaining = integer_part[:-3]
    grouped = ",".join(
        [remaining[max(i - 2, 0) : i] for i in range(len(remaining), 0, -2)][::-1]
    )
    return f"{grouped},{last_three}.{decimal_part}"


def pct_change(old: float, new: float) -> float:
    if old == 0:
        return 0.0
    return ((new - old) / old) * 100


def usd_to_inr(usd: float, rate: float = 83.0) -> float:
    return usd * rate


def inr_to_usd(inr: float, rate: float = 83.0) -> float:
    return inr / rate


def safe_divide(a: float, b: float, default: float = 0.0) -> float:
    return a / b if b != 0 else default


def truncate(value: float, decimals: int = 2) -> float:
    factor = 10 ** decimals
    return int(value * factor) / factor


def retry(func, retries: int = 3, delay: float = 1.0, backoff: float = 2.0):
    """Retry a function with exponential backoff."""
    last_exception = None
    for attempt in range(retries):
        try:
            return func()
        except Exception as e:
            last_exception = e
            wait = delay * (backoff ** attempt)
            logger.warning(f"Retry {attempt+1}/{retries} failed: {e}. Waiting {wait}s")
            time.sleep(wait)
    raise last_exception
