"""Guardian rule tests — all checks exercised independently."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from trading_bot.domain import ActionType, PortfolioState, SignalIntent
from trading_bot.guardian import Guardian

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

PORTFOLIO_1000 = PortfolioState(
    cash=1000.0,
    holdings=[],
    total_value=1000.0,
    realized_pnl=0.0,
    unrealized_pnl=0.0,
)

BUY_INTENT = SignalIntent(
    type=ActionType.BUY,
    ticker="NHPC.NS",
    quantity=5,
    target_price=80.0,
    stop_loss_price=74.0,
    reasoning="test signal",
    conviction=8,
)

SELL_INTENT = SignalIntent(
    type=ActionType.SELL,
    ticker="NHPC.NS",
    quantity=5,
    target_price=88.0,
    reasoning="take profit",
    conviction=8,
)


def _guardian() -> Guardian:
    return Guardian()


# ---------------------------------------------------------------------------
# HOLD passes immediately
# ---------------------------------------------------------------------------

def test_hold_always_approved():
    g = _guardian()
    intent = SignalIntent(type=ActionType.HOLD, ticker="CASH", quantity=0, reasoning="hold", conviction=10)
    result = g.validate(intent, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0)
    assert result.approved
    assert result.reasons == ["HOLD"]


# ---------------------------------------------------------------------------
# Conviction
# ---------------------------------------------------------------------------

def test_low_conviction_rejected():
    g = _guardian()
    intent = BUY_INTENT.model_copy(update={"conviction": 3})
    result = g.validate(intent, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert not result.approved
    assert "LOW_CONVICTION" in result.reasons


def test_min_conviction_boundary_approved():
    """Conviction == min_conviction should pass."""
    g = _guardian()
    intent = BUY_INTENT.model_copy(update={"conviction": 7})
    result = g.validate(intent, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert "LOW_CONVICTION" not in result.reasons


# ---------------------------------------------------------------------------
# Max trades per day
# ---------------------------------------------------------------------------

def test_max_trades_reached():
    g = _guardian()
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=2, daily_pnl=0.0, fill_price=80.0)
    assert not result.approved
    assert "MAX_TRADES_REACHED" in result.reasons


def test_one_trade_remaining_allowed():
    g = _guardian()
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=1, daily_pnl=0.0, fill_price=80.0)
    assert "MAX_TRADES_REACHED" not in result.reasons


# ---------------------------------------------------------------------------
# Max position size (40 % of portfolio)
# ---------------------------------------------------------------------------

def test_max_position_exceeded():
    g = _guardian()
    # 10 shares × ₹80 = ₹800 = 80 % of ₹1,000 portfolio
    large_intent = BUY_INTENT.model_copy(update={"quantity": 10})
    result = g.validate(large_intent, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert not result.approved
    assert "MAX_POSITION_EXCEEDED" in result.reasons


def test_position_within_limit():
    g = _guardian()
    # 4 shares × ₹80 = ₹320 = 32 % — under 40 %
    intent = BUY_INTENT.model_copy(update={"quantity": 4})
    result = g.validate(intent, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert "MAX_POSITION_EXCEEDED" not in result.reasons


# ---------------------------------------------------------------------------
# Cash reserve (min 20 % of portfolio must remain)
# ---------------------------------------------------------------------------

def test_min_cash_reserve_breach():
    g = _guardian()
    # Cash = ₹250 (25 % of 1000), buying 5×80=₹400 → remaining ₹-150 < 20 % reserve
    low_cash_portfolio = PORTFOLIO_1000.model_copy(update={"cash": 250.0})
    result = g.validate(BUY_INTENT, low_cash_portfolio, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert not result.approved
    assert "MIN_CASH_RESERVE_BREACH" in result.reasons


def test_cash_reserve_ok():
    g = _guardian()
    # Cash = ₹900, buying 5×80=₹400 → remaining ₹500 > 20 % of 1000
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert "MIN_CASH_RESERVE_BREACH" not in result.reasons


# ---------------------------------------------------------------------------
# Missing price — must not bypass position check
# ---------------------------------------------------------------------------

def test_missing_price_rejected():
    g = _guardian()
    intent = SignalIntent(
        type=ActionType.BUY,
        ticker="NHPC.NS",
        quantity=5,
        target_price=None,   # no target price
        reasoning="no price",
        conviction=8,
    )
    # fill_price also not supplied → should be MISSING_PRICE
    result = g.validate(intent, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0)
    assert not result.approved
    assert "MISSING_PRICE" in result.reasons


# ---------------------------------------------------------------------------
# Daily loss cap
# ---------------------------------------------------------------------------

def test_daily_loss_limit_breach():
    g = _guardian()
    # 5 % daily loss on ₹1,000 = ₹50 max loss; -₹60 triggers the cap
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=-60.0, fill_price=80.0)
    assert not result.approved
    assert "DAILY_LOSS_LIMIT_BREACH" in result.reasons


def test_daily_loss_within_limit():
    g = _guardian()
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=-30.0, fill_price=80.0)
    assert "DAILY_LOSS_LIMIT_BREACH" not in result.reasons


# ---------------------------------------------------------------------------
# Kill switch
# ---------------------------------------------------------------------------

def test_kill_switch_blocks_all_actions(tmp_path):
    kill_file = tmp_path / "KILL_SWITCH"
    kill_file.write_text("KILL")
    with patch("trading_bot.guardian.settings") as mock_settings:
        mock_settings.kill_switch_path = str(kill_file)
        mock_settings.max_trades_per_day = 2
        mock_settings.max_position_pct = 0.40
        mock_settings.min_cash_reserve_pct = 0.20
        mock_settings.max_daily_loss_pct = 0.05
        mock_settings.min_conviction = 7
        mock_settings.paper_ignore_market_hours = True
        mock_settings.tickers = ["NHPC.NS", "SUZLON.NS", "IRFC.NS", "YESBANK.NS", "NBCC.NS", "PNB.NS"]
        g = Guardian()
        result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert not result.approved
    assert "KILL_SWITCH_ACTIVE" in result.reasons


# ---------------------------------------------------------------------------
# Trading window — only tested when paper_ignore_market_hours is False
# ---------------------------------------------------------------------------

def test_blocked_trading_window():
    from datetime import datetime, timedelta, timezone
    _IST = timezone(timedelta(hours=5, minutes=30))
    # Simulate 4:00 PM IST — well outside trading hours
    fake_now = datetime(2026, 4, 2, 10, 30, 0, tzinfo=timezone.utc)  # 4 PM IST

    with patch("trading_bot.guardian.settings") as mock_settings:
        mock_settings.kill_switch_path = "./NO_KILL"
        mock_settings.max_trades_per_day = 2
        mock_settings.max_position_pct = 0.40
        mock_settings.min_cash_reserve_pct = 0.20
        mock_settings.max_daily_loss_pct = 0.05
        mock_settings.min_conviction = 7
        mock_settings.blocked_start_minutes = 15
        mock_settings.blocked_end_minutes = 15
        mock_settings.paper_ignore_market_hours = False
        mock_settings.tickers = ["NHPC.NS", "SUZLON.NS", "IRFC.NS", "YESBANK.NS", "NBCC.NS", "PNB.NS"]
        with patch("trading_bot.guardian.datetime") as mock_dt:
            mock_dt.now.return_value = fake_now.astimezone(_IST)
            g = Guardian()
            result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert "BLOCKED_TRADING_WINDOW" in result.reasons


# ---------------------------------------------------------------------------
# Ticker whitelist
# ---------------------------------------------------------------------------

def test_unknown_ticker_rejected():
    """LLM-hallucinated ticker not in settings.tickers must be rejected."""
    g = _guardian()
    hallucinated = BUY_INTENT.model_copy(update={"ticker": "RELIANCE.NS"})
    result = g.validate(hallucinated, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=2500.0)
    assert not result.approved
    assert "UNKNOWN_TICKER" in result.reasons


def test_known_ticker_allowed():
    g = _guardian()
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert "UNKNOWN_TICKER" not in result.reasons


# ---------------------------------------------------------------------------
# All checks passed — happy path
# ---------------------------------------------------------------------------

def test_all_checks_passed():
    g = _guardian()
    result = g.validate(BUY_INTENT, PORTFOLIO_1000, trade_count_today=0, daily_pnl=0.0, fill_price=80.0)
    assert result.approved
    assert result.reasons == ["ALL_CHECKS_PASSED"]
