from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trading_bot.config import settings
from trading_bot.domain import ActionType, PortfolioState, RiskDecision, SignalIntent

logger = logging.getLogger(__name__)

# IST = UTC+5:30
_IST = timezone(timedelta(hours=5, minutes=30))


def _is_blocked_trading_window() -> bool:
    """Return True if current IST time is outside valid trading window.

    NSE trading session: 9:15 AM – 3:30 PM IST.
    We add a buffer at open (blocked_start_minutes) and close (blocked_end_minutes)
    to avoid the high-volatility first/last few minutes.

    In paper mode with paper_ignore_market_hours=True this always returns False so
    manual test runs work at any hour.
    """
    if settings.paper_ignore_market_hours:
        return False

    now = datetime.now(_IST)
    market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
    market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
    trading_start = market_open + timedelta(minutes=settings.blocked_start_minutes)
    trading_end = market_close - timedelta(minutes=settings.blocked_end_minutes)

    now_t = now.replace(second=0, microsecond=0)
    blocked = not (trading_start <= now_t < trading_end)
    if blocked:
        logger.debug(
            "Trading window blocked at %s IST (window: %s – %s)",
            now_t.strftime("%H:%M"),
            trading_start.strftime("%H:%M"),
            trading_end.strftime("%H:%M"),
        )
    return blocked


class Guardian:
    def validate(
        self,
        intent: SignalIntent,
        portfolio: PortfolioState,
        trade_count_today: int,
        daily_pnl: float,
        fill_price: float | None = None,
    ) -> RiskDecision:
        violations: list[str] = []

        if Path(settings.kill_switch_path).exists():
            violations.append("KILL_SWITCH_ACTIVE")

        if intent.type == ActionType.HOLD:
            return RiskDecision(approved=True, reasons=["HOLD"])

        # Reject any ticker the LLM hallucinated that isn't in our configured universe.
        if intent.ticker not in settings.tickers:
            violations.append("UNKNOWN_TICKER")
            return RiskDecision(approved=False, reasons=violations)

        if trade_count_today >= settings.max_trades_per_day:
            violations.append("MAX_TRADES_REACHED")

        if _is_blocked_trading_window():
            violations.append("BLOCKED_TRADING_WINDOW")

        # Use fill_price if provided; fall back to target_price; then reject with
        # MISSING_PRICE if neither is available so we never silently skip the check.
        effective_price = fill_price or intent.target_price
        if effective_price is None or effective_price <= 0:
            violations.append("MISSING_PRICE")
            return RiskDecision(approved=False, reasons=violations)

        order_value = float(intent.quantity) * float(effective_price)

        if order_value > portfolio.total_value * settings.max_position_pct:
            violations.append("MAX_POSITION_EXCEEDED")

        min_cash = portfolio.total_value * settings.min_cash_reserve_pct
        if intent.type == ActionType.BUY and (portfolio.cash - order_value) < min_cash:
            violations.append("MIN_CASH_RESERVE_BREACH")

        if daily_pnl < -(portfolio.total_value * settings.max_daily_loss_pct):
            violations.append("DAILY_LOSS_LIMIT_BREACH")

        if intent.conviction < settings.min_conviction:
            violations.append("LOW_CONVICTION")

        approved = len(violations) == 0
        if not approved:
            logger.info("Guardian rejected %s %s: %s", intent.type.value, intent.ticker, violations)
        return RiskDecision(approved=approved, reasons=violations or ["ALL_CHECKS_PASSED"])
