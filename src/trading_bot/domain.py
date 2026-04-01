from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class ActionType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class MarketRegime(str, Enum):
    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"
    RANGE_BOUND = "RANGE_BOUND"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"


class SignalIntent(BaseModel):
    type: ActionType
    ticker: str
    quantity: int = Field(ge=0)
    target_price: float | None = None
    stop_loss_price: float | None = None
    reasoning: str
    conviction: int = Field(ge=1, le=10)


class TradeDecision(BaseModel):
    actions: list[SignalIntent]
    overall_reasoning: str
    cash_after_actions: float


class RiskDecision(BaseModel):
    approved: bool
    reasons: list[str]


class ValidatedOrder(BaseModel):
    intent: SignalIntent
    approved: bool
    reasons: list[str]
    idempotency_key: str


class PortfolioPosition(BaseModel):
    ticker: str
    quantity: int
    avg_price: float
    last_price: float


class PortfolioState(BaseModel):
    cash: float
    holdings: list[PortfolioPosition]
    total_value: float
    realized_pnl: float
    unrealized_pnl: float


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    PLACED = "PLACED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    ALREADY_PLACED = "ALREADY_PLACED"


class EventType(str, Enum):
    DATA_FETCHED = "DATA_FETCHED"
    BRAIN_RESPONSE = "BRAIN_RESPONSE"
    ORDER_VALIDATED = "ORDER_VALIDATED"
    ORDER_EXECUTED = "ORDER_EXECUTED"
    JOURNAL_GENERATED = "JOURNAL_GENERATED"
    SYSTEM = "SYSTEM"


class AuditEvent(BaseModel):
    timestamp: datetime
    event_type: EventType
    component: Literal["orchestrator", "data", "brain", "guardian", "executor", "dashboard", "system"]
    details: dict
    prompt_version: str | None = None
    model: str | None = None
