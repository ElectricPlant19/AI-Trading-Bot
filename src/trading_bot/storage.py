from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from trading_bot.config import settings


class Base(DeclarativeBase):
    pass


class Holding(Base):
    __tablename__ = "holdings"
    ticker: Mapped[str] = mapped_column(String(20), primary_key=True)
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    avg_price: Mapped[float] = mapped_column(Float, default=0.0)
    last_price: Mapped[float] = mapped_column(Float, default=0.0)


class OrderRecord(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    ticker: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[int] = mapped_column(Integer)
    price: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class MetaState(Base):
    __tablename__ = "meta_state"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(String(1000))


engine = create_engine(settings.database_url, future=True)


def init_db() -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        cash = session.get(MetaState, "cash")
        if cash is None:
            session.add(MetaState(key="cash", value=str(settings.initial_capital)))
        realized = session.get(MetaState, "realized_pnl")
        if realized is None:
            session.add(MetaState(key="realized_pnl", value="0"))
        trade_count = session.get(MetaState, "trade_count_today")
        if trade_count is None:
            session.add(MetaState(key="trade_count_today", value="0"))
        session.commit()


def get_meta(session: Session, key: str, default: str) -> str:
    row = session.get(MetaState, key)
    return row.value if row else default


def set_meta(session: Session, key: str, value: str) -> None:
    row = session.get(MetaState, key)
    if row:
        row.value = value
    else:
        session.add(MetaState(key=key, value=value))


def get_holdings(session: Session) -> list[Holding]:
    return list(session.scalars(select(Holding)).all())
