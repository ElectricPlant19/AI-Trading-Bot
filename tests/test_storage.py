"""Storage-layer tests — daily trade count reset."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from trading_bot.storage import Base, MetaState, get_meta, maybe_reset_daily_trade_count, set_meta

_IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def storage_engine(tmp_path, monkeypatch):
    """Isolated in-memory engine for each test."""
    db_url = f"sqlite:///{tmp_path / 'test.db'}"
    import trading_bot.storage as storage_mod

    eng = create_engine(db_url, future=True)
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        s.add(MetaState(key="trade_count_today", value="2"))
        s.add(MetaState(key="trade_reset_date", value="2026-04-01"))  # yesterday IST
        s.commit()

    monkeypatch.setattr(storage_mod, "engine", eng)
    return eng


def test_daily_reset_fires_on_new_ist_date(storage_engine):
    """Counter must reset when the IST date has changed."""
    fake_now = datetime(2026, 4, 2, 5, 0, 0, tzinfo=_IST)  # 2026-04-02 IST
    import trading_bot.storage as storage_mod

    with patch.object(storage_mod, "_IST", _IST):
        with patch("trading_bot.storage.datetime") as mock_dt:
            mock_dt.now.return_value = fake_now
            maybe_reset_daily_trade_count()

    with Session(storage_engine) as s:
        assert get_meta(s, "trade_count_today", "99") == "0"
        assert get_meta(s, "trade_reset_date", "") == "2026-04-02"


def test_daily_reset_skipped_same_date(storage_engine):
    """Counter must NOT reset when IST date matches the last reset date."""
    fake_now = datetime(2026, 4, 1, 10, 0, 0, tzinfo=_IST)  # same day as seeded
    import trading_bot.storage as storage_mod

    with patch.object(storage_mod, "_IST", _IST):
        with patch("trading_bot.storage.datetime") as mock_dt:
            mock_dt.now.return_value = fake_now
            maybe_reset_daily_trade_count()

    with Session(storage_engine) as s:
        # count should still be 2 — no reset happened
        assert get_meta(s, "trade_count_today", "99") == "2"
