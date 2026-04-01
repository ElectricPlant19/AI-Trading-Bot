"""Brain mock mode tests — regime-gated logic."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from trading_bot.brain import Brain
from trading_bot.domain import ActionType


def _brain() -> Brain:
    return Brain()


_CANDIDATES = [
    {
        "ticker": "NHPC.NS",
        "rating": 4,
        "confidence": 7,
        "direction": "LONG",
        "reasoning": "test",
        "key_signal": "ret5",
        "risk_flag": "none",
        "price": 80.0,
    }
]


def test_mock_holds_in_trending_down():
    b = _brain()
    with patch("trading_bot.brain.settings") as ms:
        ms.use_mock_llm = True
        result = b.trade_decision(_CANDIDATES, cash=1000.0, holdings=[], regime="TRENDING_DOWN")
    assert len(result.actions) == 1
    assert result.actions[0].type == ActionType.HOLD


def test_mock_holds_in_high_volatility():
    b = _brain()
    with patch("trading_bot.brain.settings") as ms:
        ms.use_mock_llm = True
        result = b.trade_decision(_CANDIDATES, cash=1000.0, holdings=[], regime="HIGH_VOLATILITY")
    assert len(result.actions) == 1
    assert result.actions[0].type == ActionType.HOLD


def test_mock_buys_in_trending_up():
    b = _brain()
    with patch("trading_bot.brain.settings") as ms:
        ms.use_mock_llm = True
        result = b.trade_decision(_CANDIDATES, cash=1000.0, holdings=[], regime="TRENDING_UP")
    assert result.actions[0].type == ActionType.BUY


def test_mock_buys_in_range_bound():
    b = _brain()
    with patch("trading_bot.brain.settings") as ms:
        ms.use_mock_llm = True
        result = b.trade_decision(_CANDIDATES, cash=1000.0, holdings=[], regime="RANGE_BOUND")
    assert result.actions[0].type == ActionType.BUY
