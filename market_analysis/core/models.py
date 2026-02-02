"""SQLAlchemy 2.0 ORM models for Market Analysis OHLCV service."""

import json

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Float,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class OHLCVCandleRow(Base):
    """OHLCV candle data from exchanges."""

    __tablename__ = "ohlcv_candles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exchange = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)          # normalized: BTC/USDT
    interval = Column(Text, nullable=False)        # 1m, 5m, 15m, 1h
    open_time = Column(BigInteger, nullable=False)    # unix ms
    close_time = Column(BigInteger, nullable=False)   # unix ms
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    volume = Column(Float, nullable=False)
    quote_volume = Column(Float, nullable=True)
    trades_count = Column(Integer, nullable=True)
    is_closed = Column(Boolean, default=True)
    collected_at = Column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("exchange", "symbol", "interval", "open_time",
                         name="uq_candles_exchange_symbol_interval_open"),
        Index("idx_candles_lookup", "symbol", "interval", "open_time"),
        Index("idx_candles_exchange", "exchange", "symbol", "interval", "open_time"),
    )

    def __repr__(self) -> str:
        return (
            f"<OHLCVCandleRow {self.exchange}:{self.symbol} "
            f"{self.interval} {self.open_time}>"
        )


class CollectionStateRow(Base):
    """Tracks collection progress per exchange/symbol/interval."""

    __tablename__ = "collection_state"

    id = Column(Integer, primary_key=True, autoincrement=True)
    exchange = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    interval = Column(Text, nullable=False)
    oldest_candle_time = Column(BigInteger, nullable=True)
    newest_candle_time = Column(BigInteger, nullable=True)
    total_candles = Column(Integer, default=0)
    status = Column(Text, default="idle")
    last_error = Column(Text, nullable=True)
    updated_at = Column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("exchange", "symbol", "interval",
                         name="uq_state_exchange_symbol_interval"),
    )

    def __repr__(self) -> str:
        return (
            f"<CollectionStateRow {self.exchange}:{self.symbol} "
            f"{self.interval} status={self.status}>"
        )


class IndicatorRow(Base):
    """Single-symbol indicator values."""

    __tablename__ = "indicators"

    id = Column(Integer, primary_key=True, autoincrement=True)
    indicator_name = Column(Text, nullable=False)
    module_name = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    interval = Column(Text, nullable=False)
    timestamp = Column(BigInteger, nullable=False)
    value = Column(Float, nullable=False)
    value_secondary = Column(Float, nullable=True)
    value_tertiary = Column(Float, nullable=True)
    meta = Column("metadata", Text, nullable=True)  # JSON string

    __table_args__ = (
        UniqueConstraint("indicator_name", "symbol", "interval", "timestamp",
                         name="uq_indicator_name_symbol_interval_ts"),
        Index("idx_indicators_lookup", "symbol", "interval",
              "indicator_name", "timestamp"),
    )

    def get_metadata(self) -> dict | None:
        if self.meta is None:
            return None
        return json.loads(self.meta)

    def __repr__(self) -> str:
        return (
            f"<IndicatorRow {self.indicator_name} {self.symbol} "
            f"{self.interval} {self.timestamp}>"
        )


class CompositeIndicatorRow(Base):
    """Cross-symbol indicator values (e.g. correlation)."""

    __tablename__ = "composite_indicators"

    id = Column(Integer, primary_key=True, autoincrement=True)
    indicator_name = Column(Text, nullable=False)
    module_name = Column(Text, nullable=False)
    symbol_a = Column(Text, nullable=False)
    symbol_b = Column(Text, nullable=False)
    interval = Column(Text, nullable=False)
    timestamp = Column(BigInteger, nullable=False)
    value = Column(Float, nullable=False)
    meta = Column("metadata", Text, nullable=True)  # JSON string

    __table_args__ = (
        UniqueConstraint("indicator_name", "symbol_a", "symbol_b",
                         "interval", "timestamp",
                         name="uq_composite_name_syma_symb_interval_ts"),
    )

    def get_metadata(self) -> dict | None:
        if self.meta is None:
            return None
        return json.loads(self.meta)

    def __repr__(self) -> str:
        return (
            f"<CompositeIndicatorRow {self.indicator_name} "
            f"{self.symbol_a}/{self.symbol_b} {self.interval}>"
        )


class ModuleRegistryRow(Base):
    """Registry of analytics modules."""

    __tablename__ = "module_registry"

    id = Column(Integer, primary_key=True, autoincrement=True)
    module_name = Column(Text, nullable=False, unique=True)
    version = Column(Text, nullable=False)
    indicators_provided = Column(Text, nullable=False)  # JSON list
    schedule = Column(Text, nullable=False)
    is_enabled = Column(Boolean, default=True)
    last_run_at = Column(Text, nullable=True)
    config = Column(Text, nullable=True)  # JSON string

    def get_indicators_provided(self) -> list[str]:
        return json.loads(self.indicators_provided)

    def get_config(self) -> dict | None:
        if self.config is None:
            return None
        return json.loads(self.config)

    def __repr__(self) -> str:
        return (
            f"<ModuleRegistryRow {self.module_name} v{self.version} "
            f"enabled={self.is_enabled}>"
        )
