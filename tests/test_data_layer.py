"""DataLayer tests — synthetic fallback behaviour."""
from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from trading_bot.data_layer import DataLayer, StockSnapshot


def _make_df(rows: int = 80) -> pd.DataFrame:
    """Create a minimal OHLCV DataFrame accepted by DataLayer."""
    import numpy as np
    dates = pd.date_range("2025-01-01", periods=rows, freq="B")
    prices = 80.0 + np.cumsum(np.random.default_rng(42).normal(0, 0.5, rows))
    return pd.DataFrame({"Close": prices}, index=dates)


def test_real_data_not_synthetic():
    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", return_value=_make_df(80)):
        snaps = dl.fetch_snapshots(["NHPC.NS"])
    assert len(snaps) == 1
    assert not snaps[0].is_synthetic


def test_empty_df_produces_synthetic():
    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", return_value=pd.DataFrame()):
        snaps = dl.fetch_snapshots(["NHPC.NS"])
    assert len(snaps) == 1
    assert snaps[0].is_synthetic


def test_short_df_produces_synthetic():
    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", return_value=_make_df(30)):
        snaps = dl.fetch_snapshots(["NHPC.NS"])
    assert snaps[0].is_synthetic


def test_exception_produces_synthetic():
    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", side_effect=RuntimeError("network error")):
        snaps = dl.fetch_snapshots(["NHPC.NS"])
    assert len(snaps) == 1
    assert snaps[0].is_synthetic


def test_synthetic_price_within_band():
    """Synthetic price should stay within the ₹10–200 target band."""
    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", return_value=pd.DataFrame()):
        snaps = dl.fetch_snapshots(["NHPC.NS", "SUZLON.NS", "IRFC.NS"])
    for s in snaps:
        assert 10 <= s.price <= 200, f"{s.ticker} synthetic price {s.price} out of band"


def test_synthetic_is_deterministic():
    """Same ticker always gets the same synthetic snapshot."""
    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", return_value=pd.DataFrame()):
        snaps1 = dl.fetch_snapshots(["NHPC.NS"])
        snaps2 = dl.fetch_snapshots(["NHPC.NS"])
    assert snaps1[0].price == snaps2[0].price
    assert snaps1[0].rsi == snaps2[0].rsi


def test_partial_failure_mixed_results():
    """One real ticker and one failing ticker → 2 snapshots, one synthetic."""
    call_count = 0

    def _side_effect(ticker, **kwargs):
        nonlocal call_count
        call_count += 1
        if "NHPC" in ticker:
            return _make_df(80)
        return pd.DataFrame()

    dl = DataLayer()
    with patch("trading_bot.data_layer.yf.download", side_effect=_side_effect):
        snaps = dl.fetch_snapshots(["NHPC.NS", "SUZLON.NS"])

    assert len(snaps) == 2
    real = next(s for s in snaps if s.ticker == "NHPC.NS")
    synth = next(s for s in snaps if s.ticker == "SUZLON.NS")
    assert not real.is_synthetic
    assert synth.is_synthetic
