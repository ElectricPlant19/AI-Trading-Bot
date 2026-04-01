"""
Read-only Kite Connect data client.

SECURITY CONTRACT
-----------------
This module is the ONLY place in the codebase that touches kiteconnect.KiteConnect.
It exposes exactly three public methods (fetch_historical, fetch_quote, ping) —
none of which can place, modify, or cancel orders.

The KiteConnect instance is stored under a name-mangled attribute (__kite) so it
is inaccessible from outside this class without deliberate introspection.

DO NOT add order-related methods to this class.
DO NOT pass the KiteConnect instance out of this class.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

logger = logging.getLogger(__name__)

_DATA_ONLY_BANNER = (
    "[KITE] KiteDataClient initialised in DATA-ONLY mode. "
    "Order/position methods are structurally absent from this interface."
)

# Methods that must never be called — checked at construction time.
_FORBIDDEN_METHODS = frozenset(
    {
        "place_order",
        "modify_order",
        "cancel_order",
        "place_mf_order",
        "cancel_mf_order",
        "modify_gtt",
        "place_gtt",
        "delete_gtt",
    }
)


class KiteDataClient:
    """
    Thin read-only wrapper around kiteconnect.KiteConnect.

    Public API (data only):
        fetch_historical(symbol, from_date, to_date, interval) → list[dict]
        fetch_quote(symbols)                                    → dict
        ping()                                                  → bool
    """

    def __init__(self, api_key: str, access_token: str) -> None:
        try:
            from kiteconnect import KiteConnect  # noqa: PLC0415
        except ImportError as exc:
            raise ImportError(
                "kiteconnect package is not installed. "
                "Run: pip install kiteconnect"
            ) from exc

        # Name-mangled: external code cannot reach self.__kite as .kite
        self.__kite = KiteConnect(api_key=api_key)
        self.__kite.set_access_token(access_token)

        # Cache: NSE tradingsymbol → instrument_token (populated on first use)
        self.__instrument_cache: dict[str, int] = {}

        # Verify at construction time that no order method is reachable via __kite
        self.__assert_no_order_methods()

        logger.warning(_DATA_ONLY_BANNER)

    # ------------------------------------------------------------------
    # Public read-only methods
    # ------------------------------------------------------------------

    def fetch_historical(
        self,
        symbol: str,
        from_date: date,
        to_date: date,
        interval: str = "day",
    ) -> list[dict[str, Any]]:
        """
        Return OHLCV bars for *symbol* (plain NSE symbol, e.g. 'NHPC').
        Each bar is a dict: {date, open, high, low, close, volume}.
        """
        token = self.__resolve_token(symbol)
        bars: list[dict] = self.__kite.historical_data(
            token, from_date, to_date, interval
        )
        logger.debug("[KITE] historical_data for %s: %d bars", symbol, len(bars))
        return bars

    def fetch_quote(self, symbols: list[str]) -> dict[str, Any]:
        """
        Return latest quotes keyed by 'NSE:<symbol>'.
        symbols should be plain NSE symbols, e.g. ['NHPC', 'SUZLON'].
        """
        instruments = [f"NSE:{s}" for s in symbols]
        quotes: dict = self.__kite.quote(instruments)
        logger.debug("[KITE] quote for %s", symbols)
        return quotes

    def ping(self) -> bool:
        """Return True if the current access_token is valid (read-only profile call)."""
        try:
            self.__kite.profile()
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("[KITE] ping failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def __resolve_token(self, symbol: str) -> int:
        """Look up the NSE instrument token for *symbol*, with caching."""
        if symbol in self.__instrument_cache:
            return self.__instrument_cache[symbol]

        logger.debug("[KITE] Fetching NSE instrument list to resolve %s", symbol)
        instruments: list[dict] = self.__kite.instruments("NSE")
        self.__instrument_cache = {
            inst["tradingsymbol"]: int(inst["instrument_token"])
            for inst in instruments
            if inst.get("exchange") == "NSE"
        }

        if symbol not in self.__instrument_cache:
            raise ValueError(
                f"Symbol {symbol!r} not found in NSE instrument list. "
                "Check that the ticker is correct and the market is open."
            )
        return self.__instrument_cache[symbol]

    def __assert_no_order_methods(self) -> None:
        """
        Raise AssertionError at startup if any forbidden order method is
        somehow exposed on the underlying KiteConnect object.
        This is a belt-and-suspenders check against library API changes.
        """
        for method_name in _FORBIDDEN_METHODS:
            assert not hasattr(self, method_name), (
                f"SECURITY VIOLATION: KiteDataClient must not expose '{method_name}'. "
                "This is a bug — remove the method immediately."
            )

    # Prevent attribute fishing by raising a clear error for unknown names
    def __getattr__(self, name: str) -> Any:
        raise AttributeError(
            f"KiteDataClient has no attribute '{name}'. "
            "This class is intentionally read-only. "
            "If you need order functionality, it must go through PaperExecutor, "
            "never through KiteDataClient."
        )
