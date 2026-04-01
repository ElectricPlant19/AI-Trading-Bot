"""PaperExecutor tests — idempotency, portfolio accounting, edge cases."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_bot.domain import ActionType, OrderStatus, SignalIntent
from trading_bot.executor import PaperExecutor
from trading_bot.storage import Base, MetaState


# ---------------------------------------------------------------------------
# In-memory DB fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def executor(tmp_path, monkeypatch):
    """Return a PaperExecutor backed by a fresh in-memory SQLite DB."""
    db_url = f"sqlite:///{tmp_path / 'test.db'}"
    import trading_bot.storage as storage_mod
    test_engine = create_engine(db_url, future=True)
    Base.metadata.create_all(test_engine)
    # Seed initial cash
    with Session(test_engine) as s:
        s.add(MetaState(key="cash", value="1000.0"))
        s.add(MetaState(key="realized_pnl", value="0"))
        s.add(MetaState(key="trade_count_today", value="0"))
        s.commit()

    monkeypatch.setattr(storage_mod, "engine", test_engine)
    import trading_bot.executor as exec_mod
    monkeypatch.setattr(exec_mod, "engine", test_engine)
    return PaperExecutor()


def _buy_intent(ticker: str = "NHPC.NS", qty: int = 5) -> SignalIntent:
    return SignalIntent(
        type=ActionType.BUY,
        ticker=ticker,
        quantity=qty,
        target_price=80.0,
        reasoning="test buy",
        conviction=8,
    )


def _sell_intent(ticker: str = "NHPC.NS", qty: int = 5) -> SignalIntent:
    return SignalIntent(
        type=ActionType.SELL,
        ticker=ticker,
        quantity=qty,
        target_price=88.0,
        reasoning="test sell",
        conviction=8,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_initial_portfolio(executor):
    p = executor.current_portfolio()
    assert p.cash == 1000.0
    assert p.holdings == []
    assert p.total_value == 1000.0


def test_buy_reduces_cash(executor):
    result = executor.execute(_buy_intent(qty=5), fill_price=80.0)
    assert result.status == OrderStatus.PLACED
    p = executor.current_portfolio()
    assert p.cash == pytest.approx(1000.0 - 5 * 80.0)
    assert len(p.holdings) == 1
    assert p.holdings[0].ticker == "NHPC.NS"
    assert p.holdings[0].quantity == 5


def test_sell_after_buy(executor):
    executor.execute(_buy_intent(qty=5), fill_price=80.0)
    result = executor.execute(_sell_intent(qty=5), fill_price=90.0)
    assert result.status == OrderStatus.PLACED
    p = executor.current_portfolio()
    # cash = 1000 - 400 + 450 = 1050
    assert p.cash == pytest.approx(1050.0)
    assert p.realized_pnl == pytest.approx((90.0 - 80.0) * 5)


def test_idempotency_same_call(executor):
    """Calling execute twice with identical parameters returns ALREADY_PLACED."""
    r1 = executor.execute(_buy_intent(qty=5), fill_price=80.0)
    r2 = executor.execute(_buy_intent(qty=5), fill_price=80.0)
    assert r1.status == OrderStatus.PLACED
    assert r2.status == OrderStatus.ALREADY_PLACED
    # Portfolio should only reflect one fill
    p = executor.current_portfolio()
    assert p.holdings[0].quantity == 5


def test_idempotency_different_price(executor):
    """Different fill prices produce different idempotency keys → two separate orders."""
    r1 = executor.execute(_buy_intent(qty=5), fill_price=80.0)
    r2 = executor.execute(_buy_intent(qty=5), fill_price=81.0)
    assert r1.status == OrderStatus.PLACED
    assert r2.status == OrderStatus.PLACED
    p = executor.current_portfolio()
    assert p.holdings[0].quantity == 10


def test_hold_is_noop(executor):
    intent = SignalIntent(type=ActionType.HOLD, ticker="CASH", quantity=0, reasoning="hold", conviction=10)
    result = executor.execute(intent, fill_price=0.0)
    assert result.status == OrderStatus.PLACED
    p = executor.current_portfolio()
    assert p.cash == 1000.0


def test_sell_more_than_holding_fails(executor):
    executor.execute(_buy_intent(qty=5), fill_price=80.0)
    result = executor.execute(_sell_intent(qty=10), fill_price=88.0)
    assert result.status == OrderStatus.FAILED


def test_buy_insufficient_cash_fails(executor):
    # Try to buy 20 shares @ ₹80 = ₹1,600 > ₹1,000 cash
    result = executor.execute(_buy_intent(qty=20), fill_price=80.0)
    assert result.status == OrderStatus.FAILED


def test_trade_count_increments(executor):
    assert executor.get_trade_count_today() == 0
    executor.execute(_buy_intent(qty=2), fill_price=80.0)
    assert executor.get_trade_count_today() == 1


def test_average_price_weighted(executor):
    """Buying in two tranches should produce a weighted avg_price."""
    executor.execute(_buy_intent(qty=4), fill_price=80.0)
    executor.execute(_buy_intent(qty=4), fill_price=84.0)
    p = executor.current_portfolio()
    assert p.holdings[0].avg_price == pytest.approx(82.0)


def test_update_last_prices_refreshes_unrealized_pnl(executor):
    """update_last_prices() must update last_price so unrealized P&L is current."""
    executor.execute(_buy_intent(qty=5), fill_price=80.0)
    # Price rises to ₹90 — simulate next cycle's data fetch
    executor.update_last_prices({"NHPC.NS": 90.0})
    p = executor.current_portfolio()
    assert p.holdings[0].last_price == pytest.approx(90.0)
    # unrealized P&L = (90 - 80) * 5 = ₹50
    assert p.unrealized_pnl == pytest.approx(50.0)


def test_update_last_prices_ignores_unknown_tickers(executor):
    """Prices for tickers we don't hold should not raise or corrupt state."""
    executor.update_last_prices({"RELIANCE.NS": 2500.0})  # not held
    p = executor.current_portfolio()
    assert p.holdings == []
