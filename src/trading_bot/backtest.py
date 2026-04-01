from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class BacktestResult:
    total_return_pct: float
    trades: int
    max_drawdown_pct: float


def run_simple_backtest(portfolio_values: list[float]) -> BacktestResult:
    if len(portfolio_values) < 2:
        return BacktestResult(total_return_pct=0.0, trades=0, max_drawdown_pct=0.0)
    series = pd.Series(portfolio_values, dtype=float)
    total_return = float((series.iloc[-1] / series.iloc[0] - 1) * 100)
    roll_max = series.cummax()
    drawdowns = (series - roll_max) / roll_max
    max_drawdown = float(drawdowns.min() * 100)
    return BacktestResult(total_return_pct=total_return, trades=len(portfolio_values) - 1, max_drawdown_pct=max_drawdown)
