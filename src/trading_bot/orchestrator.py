from __future__ import annotations

import logging
from datetime import datetime, timezone

from trading_bot.brain import Brain
from trading_bot.config import settings
from trading_bot.data_layer import DataLayer
from trading_bot.domain import AuditEvent, EventType
from trading_bot.executor import PaperExecutor
from trading_bot.guardian import Guardian
from trading_bot.logging_utils import AuditLogger
from trading_bot.storage import maybe_reset_daily_trade_count

logger = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self) -> None:
        self.data = DataLayer()
        self.brain = Brain()
        self.guardian = Guardian()
        self.executor = PaperExecutor()
        self.audit = AuditLogger()

    def run_cycle(self) -> dict:
        # Reset trade counter if the IST calendar date has rolled over since last run.
        maybe_reset_daily_trade_count()

        snapshots = self.data.fetch_snapshots(settings.tickers)

        synthetic_tickers = [s.ticker for s in snapshots if s.is_synthetic]
        self.audit.log(
            AuditEvent(
                timestamp=datetime.now(timezone.utc),
                event_type=EventType.DATA_FETCHED,
                component="data",
                details={
                    "count": len(snapshots),
                    "synthetic": synthetic_tickers,
                },
            )
        )

        if not snapshots:
            logger.warning("No market data available — aborting cycle.")
            return {"status": "no_data"}

        if synthetic_tickers:
            logger.warning("Synthetic data in use for: %s", synthetic_tickers)

        market_context = {
            "nifty_5d": round(sum(s.ret5 for s in snapshots) / len(snapshots), 3),
            "nifty_20d": round(sum(s.ret20 for s in snapshots) / len(snapshots), 3),
        }
        regime = self.brain.classify_regime(market_context)
        candidates = [s.__dict__ for s in snapshots]
        ranked = self.brain.screen_stocks(candidates, regime.suggested_posture)
        price_map = {s.ticker: s.price for s in snapshots}
        # Keep Holding.last_price current so dashboard P&L reflects today's prices.
        self.executor.update_last_prices(price_map)
        ranked_with_price = [
            {**item, "price": price_map.get(item["ticker"], 0.0)}
            for item in ranked
        ]

        # Snapshot portfolio ONCE — consistent state for the entire decision cycle.
        portfolio = self.executor.current_portfolio()
        trade_count = self.executor.get_trade_count_today()
        daily_pnl = portfolio.realized_pnl + portfolio.unrealized_pnl

        decision = self.brain.trade_decision(
            top_candidates=ranked_with_price[:3],
            cash=portfolio.cash,
            holdings=[h.model_dump() for h in portfolio.holdings],
            regime=regime.regime.value,
        )
        self.audit.log(
            AuditEvent(
                timestamp=datetime.now(timezone.utc),
                event_type=EventType.BRAIN_RESPONSE,
                component="brain",
                details=decision.model_dump(),
                prompt_version=self.brain.prompt_version,
                model=settings.openrouter_model,
            )
        )

        executed: list[dict] = []
        for intent in decision.actions:
            fill_price = price_map.get(intent.ticker, intent.target_price or 0.0)

            risk = self.guardian.validate(
                intent=intent,
                portfolio=portfolio,
                trade_count_today=trade_count,
                daily_pnl=daily_pnl,
                fill_price=fill_price,
            )
            self.audit.log(
                AuditEvent(
                    timestamp=datetime.now(timezone.utc),
                    event_type=EventType.ORDER_VALIDATED,
                    component="guardian",
                    details={"intent": intent.model_dump(), "risk": risk.model_dump()},
                )
            )
            if risk.approved:
                result = self.executor.execute(intent, fill_price)
                # Keep trade_count in sync within the cycle so later intents see
                # the updated count without another DB round-trip.
                if result.status.value == "PLACED":
                    trade_count += 1
                    # Refresh portfolio snapshot so cash balance reflects the fill.
                    portfolio = self.executor.current_portfolio()
                    daily_pnl = portfolio.realized_pnl + portfolio.unrealized_pnl
                executed.append({
                    "intent": intent.model_dump(),
                    "result": result.status.value,
                    "message": result.message,
                })
                self.audit.log(
                    AuditEvent(
                        timestamp=datetime.now(timezone.utc),
                        event_type=EventType.ORDER_EXECUTED,
                        component="executor",
                        details={"intent": intent.model_dump(), "result": result.status.value},
                    )
                )
            else:
                executed.append({
                    "intent": intent.model_dump(),
                    "result": "REJECTED",
                    "reasons": risk.reasons,
                })

        final_portfolio = self.executor.current_portfolio()
        journal = self.brain.generate_journal(
            {
                "regime": regime.model_dump(),
                "decision": decision.model_dump(),
                "executed": executed,
                "portfolio": final_portfolio.model_dump(),
            }
        )
        self.audit.log(
            AuditEvent(
                timestamp=datetime.now(timezone.utc),
                event_type=EventType.JOURNAL_GENERATED,
                component="orchestrator",
                details={"journal": journal},
            )
        )
        return {
            "status": "ok",
            "regime": regime.model_dump(),
            "decision": decision.model_dump(),
            "executed": executed,
            "portfolio": final_portfolio.model_dump(),
            "journal": journal,
        }
