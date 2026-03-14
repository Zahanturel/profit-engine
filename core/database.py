"""
SQLite database for trade history, performance metrics, and audit logging.
"""

import os
import logging
from datetime import datetime, timezone
from sqlalchemy import (
    create_engine, Column, Integer, Float, String, DateTime, Boolean, Text,
    Index,
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

logger = logging.getLogger(__name__)
Base = declarative_base()


class Trade(Base):
    __tablename__ = "trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    symbol = Column(String(20), nullable=False)
    side = Column(String(10), nullable=False)       # long / short
    strategy = Column(String(30), nullable=False)
    entry_price = Column(Float, nullable=False)
    exit_price = Column(Float, nullable=True)
    quantity = Column(Float, nullable=False)
    leverage = Column(Integer, default=1)
    stop_loss = Column(Float, nullable=True)
    take_profit = Column(Float, nullable=True)
    pnl_usd = Column(Float, default=0.0)
    pnl_pct = Column(Float, default=0.0)
    fee_usd = Column(Float, default=0.0)
    status = Column(String(15), default="open")     # open / closed / cancelled
    close_reason = Column(String(30), nullable=True)  # tp / sl / trailing / manual / signal
    duration_seconds = Column(Integer, nullable=True)
    notes = Column(Text, nullable=True)

    __table_args__ = (
        Index("idx_trades_status", "status"),
        Index("idx_trades_symbol", "symbol"),
        Index("idx_trades_timestamp", "timestamp"),
    )


class DailySnapshot(Base):
    __tablename__ = "daily_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(String(10), unique=True, nullable=False)  # YYYY-MM-DD
    starting_balance_usd = Column(Float, nullable=False)
    ending_balance_usd = Column(Float, nullable=False)
    trades_taken = Column(Integer, default=0)
    wins = Column(Integer, default=0)
    losses = Column(Integer, default=0)
    total_pnl_usd = Column(Float, default=0.0)
    best_trade_pnl = Column(Float, default=0.0)
    worst_trade_pnl = Column(Float, default=0.0)
    max_drawdown_pct = Column(Float, default=0.0)
    fees_paid_usd = Column(Float, default=0.0)


class AuditLog(Base):
    """Every decision made by the risk/protection system is logged here."""
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    component = Column(String(30), nullable=False)   # risk_manager, executor, etc.
    action = Column(String(50), nullable=False)
    details = Column(Text, nullable=True)
    balance_at_time = Column(Float, nullable=True)

    __table_args__ = (
        Index("idx_audit_timestamp", "timestamp"),
    )


class BotState(Base):
    """Persist bot state across restarts."""
    __tablename__ = "bot_state"

    key = Column(String(50), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Database:
    def __init__(self, db_url: str = "sqlite:///data/trades.db"):
        db_path = db_url.replace("sqlite:///", "")
        db_dir = os.path.dirname(db_path)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

        self.engine = create_engine(db_url, echo=False)
        Base.metadata.create_all(self.engine)
        self._Session = sessionmaker(bind=self.engine)
        logger.info(f"Database initialized at {db_url}")

    def get_session(self) -> Session:
        return self._Session()

    # --- Trade CRUD ---
    def record_trade(self, **kwargs) -> Trade:
        session = self.get_session()
        try:
            trade = Trade(**kwargs)
            session.add(trade)
            session.commit()
            session.refresh(trade)
            logger.info(f"Trade #{trade.id} recorded: {trade.symbol} {trade.side}")
            return trade
        finally:
            session.close()

    def close_trade(self, trade_id: int, exit_price: float, pnl_usd: float,
                    pnl_pct: float, fee_usd: float, close_reason: str,
                    duration_seconds: int) -> None:
        session = self.get_session()
        try:
            trade = session.query(Trade).filter_by(id=trade_id).first()
            if trade:
                trade.exit_price = exit_price
                trade.pnl_usd = pnl_usd
                trade.pnl_pct = pnl_pct
                trade.fee_usd = fee_usd
                trade.status = "closed"
                trade.close_reason = close_reason
                trade.duration_seconds = duration_seconds
                session.commit()
                logger.info(f"Trade #{trade_id} closed: PnL ${pnl_usd:.4f} ({close_reason})")
        finally:
            session.close()

    def get_open_trades(self) -> list[Trade]:
        session = self.get_session()
        try:
            return session.query(Trade).filter_by(status="open").all()
        finally:
            session.close()

    def get_trades_today(self) -> list[Trade]:
        session = self.get_session()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        try:
            return (
                session.query(Trade)
                .filter(Trade.timestamp >= today)
                .all()
            )
        finally:
            session.close()

    def get_total_trade_count(self) -> int:
        session = self.get_session()
        try:
            return session.query(Trade).count()
        finally:
            session.close()

    # --- Daily Snapshot ---
    def save_daily_snapshot(self, **kwargs) -> None:
        session = self.get_session()
        try:
            snap = DailySnapshot(**kwargs)
            session.merge(snap)
            session.commit()
        finally:
            session.close()

    # --- Audit Log ---
    def log_audit(self, component: str, action: str, details: str = "",
                  balance: float = None) -> None:
        session = self.get_session()
        try:
            entry = AuditLog(
                component=component, action=action,
                details=details, balance_at_time=balance,
            )
            session.add(entry)
            session.commit()
        finally:
            session.close()

    # --- Bot State ---
    def get_state(self, key: str, default: str = None) -> str | None:
        session = self.get_session()
        try:
            row = session.query(BotState).filter_by(key=key).first()
            return row.value if row else default
        finally:
            session.close()

    def set_state(self, key: str, value: str) -> None:
        session = self.get_session()
        try:
            row = BotState(key=key, value=value,
                           updated_at=datetime.now(timezone.utc))
            session.merge(row)
            session.commit()
        finally:
            session.close()
