from __future__ import annotations

from dataclasses import dataclass

from trading_bot.domain import SignalIntent


@dataclass
class LiveExecutionResult:
    accepted: bool
    broker_order_id: str | None
    message: str


class LiveExecutor:
    """
    Stub adapter for future broker integration.
    Keeps interface compatible with PaperExecutor.
    """

    def place_order(self, intent: SignalIntent) -> LiveExecutionResult:
        return LiveExecutionResult(
            accepted=False,
            broker_order_id=None,
            message="Live executor not enabled. Keep paper mode active.",
        )
