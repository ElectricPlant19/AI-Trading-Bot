from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd
import ta
import yfinance as yf

logger = logging.getLogger(__name__)


@dataclass
class StockSnapshot:
    ticker: str
    price: float
    ret5: float
    ret20: float
    rsi: float
    sma20: float
    sma50: float
    macd_signal: float
    is_synthetic: bool = field(default=False)


def _synthetic_snapshot(ticker: str, rng: random.Random) -> StockSnapshot:
    """Generate a deterministic synthetic snapshot for paper-trading when live data
    is unavailable.  Clearly flagged with is_synthetic=True so downstream components
    can warn the user."""
    base = rng.uniform(20, 180)  # Stay within the ₹10-200 target band
    return StockSnapshot(
        ticker=ticker,
        price=round(base, 2),
        ret5=round(rng.uniform(-2.5, 2.5), 2),
        ret20=round(rng.uniform(-6.0, 6.0), 2),
        rsi=round(rng.uniform(35, 65), 2),
        sma20=round(base * rng.uniform(0.97, 1.03), 2),
        sma50=round(base * rng.uniform(0.95, 1.05), 2),
        macd_signal=round(rng.uniform(-1.5, 1.5), 3),
        is_synthetic=True,
    )


def _nse_symbol(ticker: str) -> str:
    """Strip exchange suffix so yfinance 'NHPC.NS' becomes Kite 'NHPC'."""
    return ticker.split(".")[0]


def _compute_snapshot_from_df(ticker: str, df: pd.DataFrame) -> StockSnapshot:
    """Compute a StockSnapshot from a OHLCV DataFrame with a 'Close' column."""
    close = df["Close"]
    if hasattr(close, "columns"):
        close = close.iloc[:, 0]
    close = close.astype(float).squeeze()

    rsi_series = ta.momentum.rsi(close, window=14).fillna(50.0)
    sma20 = ta.trend.sma_indicator(close, window=20).fillna(close)
    sma50 = ta.trend.sma_indicator(close, window=50).fillna(close)
    macd = ta.trend.macd_signal(close).fillna(0.0)
    latest = float(close.iloc[-1])
    ret5 = float((latest / close.iloc[-6] - 1) * 100) if len(close) > 6 else 0.0
    ret20 = float((latest / close.iloc[-21] - 1) * 100) if len(close) > 21 else 0.0
    return StockSnapshot(
        ticker=ticker,
        price=latest,
        ret5=ret5,
        ret20=ret20,
        rsi=float(rsi_series.iloc[-1]),
        sma20=float(sma20.iloc[-1]),
        sma50=float(sma50.iloc[-1]),
        macd_signal=float(macd.iloc[-1]),
        is_synthetic=False,
    )


class DataLayer:
    """Fetch market snapshots from Kite Connect (preferred) or yfinance (fallback).

    Priority order per ticker:
        1. Kite Connect historical_data  (when KITE_API_KEY + KITE_ACCESS_TOKEN set)
        2. yfinance download             (always available, often rate-limited)
        3. Deterministic synthetic data  (paper-trading fallback, flagged is_synthetic=True)

    Security: Kite is accessed exclusively through KiteDataClient which exposes
    zero order methods. This class never imports kiteconnect directly.
    """

    def __init__(self) -> None:
        from trading_bot.config import settings  # local import avoids circular deps

        self._kite = None
        if settings.kite_enabled:
            try:
                from trading_bot.kite_client import KiteDataClient  # noqa: PLC0415
                self._kite = KiteDataClient(
                    api_key=settings.kite_api_key,
                    access_token=settings.kite_access_token,
                )
                if not self._kite.ping():
                    logger.error(
                        "[KITE] Access token is invalid or expired. "
                        "Run `python scripts/kite_login.py` to refresh. "
                        "Falling back to yfinance."
                    )
                    self._kite = None
            except Exception as exc:  # noqa: BLE001
                logger.error("[KITE] Failed to initialise KiteDataClient: %s. Falling back to yfinance.", exc)
                self._kite = None

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def fetch_snapshots(self, tickers: list[str]) -> list[StockSnapshot]:
        result: list[StockSnapshot] = []
        failed: list[str] = []

        for ticker in tickers:
            snap = (
                self._fetch_via_kite(ticker)
                if self._kite is not None
                else self._fetch_via_yfinance(ticker)
            )
            if snap is not None:
                result.append(snap)
            else:
                failed.append(ticker)

        if failed:
            logger.warning(
                "SYNTHETIC DATA IN USE for: %s — decisions based on these are simulated, not real.",
                ", ".join(failed),
            )
            for ticker in failed:
                seed = int.from_bytes(ticker.encode()[:4], "big") % (2**31)
                rng = random.Random(seed)
                result.append(_synthetic_snapshot(ticker, rng))

        return result

    def to_dataframe(self, snapshots: list[StockSnapshot]) -> pd.DataFrame:
        return pd.DataFrame([snapshot.__dict__ for snapshot in snapshots])

    # ------------------------------------------------------------------
    # Private fetch helpers
    # ------------------------------------------------------------------

    def _fetch_via_kite(self, ticker: str) -> StockSnapshot | None:
        """Fetch via KiteDataClient.  Returns None on any failure."""
        symbol = _nse_symbol(ticker)
        end = datetime.now(timezone.utc).date()
        start = (datetime.now(timezone.utc) - timedelta(days=120)).date()
        try:
            bars = self._kite.fetch_historical(symbol, start, end, interval="day")
            if not bars or len(bars) < 60:
                logger.warning(
                    "[KITE] Insufficient data for %s (got %d bars, need 60). Using synthetic.",
                    ticker,
                    len(bars) if bars else 0,
                )
                return None

            df = pd.DataFrame(bars)
            df = df.rename(columns={"date": "Date", "close": "Close"})
            df = df.set_index("Date")

            if len(df) < 60:
                return None

            return _compute_snapshot_from_df(ticker, df)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[KITE] Failed to fetch %s: %s. Will try yfinance.", ticker, exc)
            # Cascade to yfinance rather than going straight to synthetic
            return self._fetch_via_yfinance(ticker)

    def _fetch_via_yfinance(self, ticker: str) -> StockSnapshot | None:
        """Fetch via yfinance.  Returns None on failure or insufficient rows."""
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=120)
        try:
            df = yf.download(
                ticker,
                start=start.date(),
                end=end.date(),
                interval="1d",
                progress=False,
                auto_adjust=True,
            )
            if df.empty or len(df) < 60:
                logger.warning(
                    "Insufficient data for %s via yfinance (got %d rows, need 60). "
                    "Will substitute synthetic snapshot.",
                    ticker,
                    len(df),
                )
                return None

            return _compute_snapshot_from_df(ticker, df)
        except Exception as exc:  # noqa: BLE001
            logger.warning("yfinance failed for %s: %s. Using synthetic snapshot.", ticker, exc)
            return None
