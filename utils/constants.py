"""
Global constants for the trading bot.
"""

# Bot identity
BOT_NAME = "ProfitEngine"
BOT_VERSION = "1.0.0"

# Trade sides
LONG = "long"
SHORT = "short"

# Order types
MARKET = "market"
LIMIT = "limit"
STOP_LOSS = "stop_loss"
TAKE_PROFIT = "take_profit"

# Trade states
TRADE_OPEN = "open"
TRADE_CLOSED = "closed"
TRADE_CANCELLED = "cancelled"

# Bot states
STATE_RUNNING = "running"
STATE_PAUSED = "paused"
STATE_STOPPED = "stopped"
STATE_CALIBRATING = "calibrating"
STATE_HALTED = "halted"  # Emergency halt

# Strategy names
STRATEGY_SCALPER = "scalper"
STRATEGY_MOMENTUM = "momentum"
STRATEGY_GRID = "grid"
STRATEGY_FUNDING = "funding_rate"

# Risk thresholds
MIN_BALANCE_BUFFER = 0.95  # Halt if balance drops to 95% of principal
MAX_CONSECUTIVE_LOSSES = 5

# Time constants
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
SECONDS_PER_DAY = 86400

# INR conversion (approximate, updated at runtime)
DEFAULT_USD_INR_RATE = 83.0
