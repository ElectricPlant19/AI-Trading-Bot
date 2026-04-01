from trading_bot.backtest import run_simple_backtest


def test_backtest_metrics():
    result = run_simple_backtest([1000, 990, 1010, 1030])
    assert result.trades == 3
    assert result.total_return_pct > 0
    assert result.max_drawdown_pct <= 0
