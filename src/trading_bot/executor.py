from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from trading_bot.domain import ActionType, OrderStatus, PortfolioPosition, PortfolioState, SignalIntent
from trading_bot.storage import Holding, OrderRecord, engine, get_holdings, get_meta, set_meta


@dataclass
class ExecutionResult:
    status: OrderStatus
    message: str


class PaperExecutor:
    def current_portfolio(self) -> PortfolioState:
        with Session(engine) as session:
            holdings = get_holdings(session)
            cash = float(get_meta(session, "cash", "0"))
            realized = float(get_meta(session, "realized_pnl", "0"))
            positions = [
                PortfolioPosition(
                    ticker=h.ticker,
                    quantity=h.quantity,
                    avg_price=h.avg_price,
                    last_price=h.last_price,
                )
                for h in holdings
                if h.quantity > 0
            ]
            unrealized = sum((p.last_price - p.avg_price) * p.quantity for p in positions)
            total = cash + sum(p.last_price * p.quantity for p in positions)
            return PortfolioState(
                cash=cash,
                holdings=positions,
                total_value=total,
                realized_pnl=realized,
                unrealized_pnl=unrealized,
            )

    def get_trade_count_today(self) -> int:
        with Session(engine) as session:
            return int(get_meta(session, "trade_count_today", "0"))

    def update_last_prices(self, price_map: dict[str, float]) -> None:
        """Refresh Holding.last_price with current market prices from this cycle.

        Called once per cycle after data is fetched so unrealized P&L on the
        dashboard reflects today's prices, not the last fill price.
        """
        with Session(engine) as session:
            holdings = get_holdings(session)
            updated = [h for h in holdings if h.ticker in price_map]
            for h in updated:
                h.last_price = price_map[h.ticker]
            if updated:
                session.commit()

    def execute(self, intent: SignalIntent, fill_price: float) -> ExecutionResult:
        if intent.type == ActionType.HOLD:
            return ExecutionResult(OrderStatus.PLACED, "No-op HOLD action")
        key = self._idempotency_key(intent, fill_price)
        with Session(engine) as session:
            existing = session.query(OrderRecord).filter_by(idempotency_key=key).first()
            if existing:
                return ExecutionResult(OrderStatus.ALREADY_PLACED, "Order already placed")

            order = OrderRecord(
                idempotency_key=key,
                ticker=intent.ticker,
                action=intent.type.value,
                quantity=intent.quantity,
                price=fill_price,
                status=OrderStatus.PENDING.value,
                reason=intent.reasoning[:450],
                created_at=datetime.now(timezone.utc),
            )
            session.add(order)
            session.flush()
            try:
                self._apply_portfolio_change(session, intent, fill_price)
                order.status = OrderStatus.PLACED.value
                self._inc_trade_count(session)
                session.commit()
                return ExecutionResult(OrderStatus.PLACED, "Paper order executed")
            except Exception as exc:  # pragma: no cover
                order.status = OrderStatus.FAILED.value
                order.reason = str(exc)[:450]
                session.commit()
                return ExecutionResult(OrderStatus.FAILED, str(exc))

    def _apply_portfolio_change(self, session: Session, intent: SignalIntent, price: float) -> None:
        cash = float(get_meta(session, "cash", "0"))
        holding = session.get(Holding, intent.ticker)
        if holding is None:
            holding = Holding(ticker=intent.ticker, quantity=0, avg_price=0.0, last_price=price)
            session.add(holding)
        if intent.type == ActionType.BUY:
            cost = intent.quantity * price
            if cash < cost:
                raise ValueError("Insufficient virtual cash")
            new_qty = holding.quantity + intent.quantity
            if new_qty > 0:
                holding.avg_price = ((holding.quantity * holding.avg_price) + cost) / new_qty
            holding.quantity = new_qty
            holding.last_price = price
            set_meta(session, "cash", str(cash - cost))
        elif intent.type == ActionType.SELL:
            if holding.quantity < intent.quantity:
                raise ValueError("Cannot sell more than holding quantity")
            proceeds = intent.quantity * price
            realized = float(get_meta(session, "realized_pnl", "0"))
            realized += (price - holding.avg_price) * intent.quantity
            holding.quantity -= intent.quantity
            holding.last_price = price
            if holding.quantity == 0:
                holding.avg_price = 0.0
            set_meta(session, "cash", str(cash + proceeds))
            set_meta(session, "realized_pnl", str(realized))

    def _idempotency_key(self, intent: SignalIntent, fill_price: float) -> str:
        raw = f"{intent.type}:{intent.ticker}:{intent.quantity}:{round(fill_price, 2)}:{datetime.now(timezone.utc).date()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _inc_trade_count(self, session: Session) -> None:
        count = int(get_meta(session, "trade_count_today", "0"))
        set_meta(session, "trade_count_today", str(count + 1))
