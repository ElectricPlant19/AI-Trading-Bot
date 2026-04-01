# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Install (requires Python ≥ 3.11, activate venv first)
pip install -r requirements.txt

# Run all tests
python -m pytest

# Run a single test file
python -m pytest tests/test_guardian.py -v

# Run a single test by name
python -m pytest tests/test_guardian.py::test_all_checks_passed -v

# One-shot cycle (mock LLM, prints JSON result)
python -m trading_bot.main --mode once

# Dashboard at http://127.0.0.1:8000
python -m trading_bot.main --mode dashboard

# Scheduled runs (default 1 h interval)
python -m trading_bot.main --mode scheduler --interval-seconds 3600

# Refresh Kite access token (run each morning before starting the bot)
python scripts/kite_login.py
```

`PYTHONPATH` is set automatically via `pyproject.toml` (`pythonpath = ["src"]`), so tests and direct module runs work without any extra env var.

## Architecture

The bot is split into three independent layers that communicate only via domain models (`domain.py`). **The LLM never touches the broker; every order must pass the Guardian before execution.**

```
DataLayer → Brain → Guardian → PaperExecutor
                ↑                    ↑
           Orchestrator coordinates both
```

### Layer responsibilities

| Module | Role |
|---|---|
| `data_layer.py` | Fetches OHLCV from Kite Connect (preferred) or yfinance (fallback). Falls back to deterministic synthetic snapshots per-ticker (flagged `is_synthetic=True`) when both fail. Priority: Kite → yfinance → synthetic. |
| `kite_client.py` | Read-only wrapper around `kiteconnect.KiteConnect`. Only three public methods: `fetch_historical`, `fetch_quote`, `ping`. The KiteConnect instance is name-mangled (`__kite`) and inaccessible externally. Zero order methods exist on this class. |
| `brain.py` | Calls OpenRouter (`USE_MOCK_LLM=true` by default). Four methods: `classify_regime` → `screen_stocks` → `trade_decision` → `generate_journal`. Prompts loaded from `config/prompts/*.txt`. One repair-retry on malformed JSON, then raises. Mock mode respects regime: HOLDs in TRENDING_DOWN/HIGH_VOLATILITY. |
| `guardian.py` | Pure deterministic rule engine. Validates a `SignalIntent` against the current `PortfolioState`. Returns `RiskDecision(approved, reasons)`. **Never modified to relax rules without explicit instruction.** |
| `executor.py` | `PaperExecutor` — SQLite-backed virtual fills. Idempotency key = SHA-256 of `type:ticker:qty:price:date`. `update_last_prices(price_map)` refreshes holding prices each cycle. |
| `orchestrator.py` | Runs the full cycle: reset daily count → fetch → update prices → regime → screen → decide → validate → execute → journal. Snapshots portfolio **once** before the intent loop to keep risk checks consistent. |
| `dashboard.py` | FastAPI + HTMX + Tailwind CDN. Five HTMX fragments auto-refresh: status bar, portfolio, Brain panel, activity log, controls. All DB/user values HTML-escaped via `html.escape()`. |
| `logging_utils.py` | `AuditLogger` appends newline-delimited JSON to `logs/audit.log`. Every cycle event is logged here. |
| `storage.py` | SQLAlchemy models: `Holding`, `OrderRecord`, `MetaState`. `init_db()` seeds cash on first run. `maybe_reset_daily_trade_count()` resets the trade counter at IST midnight automatically. |

### Configuration

All settings live in `config.py` (`pydantic-settings`). `.env` overrides defaults. Key settings:

- `USE_MOCK_LLM=true` — no real API calls; deterministic mock responses
- `MARKET_TICKERS` — comma-separated NSE tickers; must be in ₹10–200 range for ₹1,000 capital
- `PAPER_IGNORE_MARKET_HOURS=true` — skips IST trading-window check so test runs work any time
- `KILL_SWITCH_PATH=./KILL_SWITCH` — Guardian blocks all trades if this file exists
- `KITE_API_KEY` / `KITE_API_SECRET` / `KITE_ACCESS_TOKEN` — Kite Connect credentials (leave blank to use yfinance fallback). Token expires daily; refresh with `python scripts/kite_login.py`.

### Guardian rules (non-negotiable)

`MAX_POSITION_EXCEEDED` (40%), `MIN_CASH_RESERVE_BREACH` (20% must stay liquid), `MAX_TRADES_REACHED` (2/day), `LOW_CONVICTION` (<7/10), `DAILY_LOSS_LIMIT_BREACH` (5%), `BLOCKED_TRADING_WINDOW` (IST, bypassed by `paper_ignore_market_hours`), `MISSING_PRICE` (no fill or target price), `KILL_SWITCH_ACTIVE`, `UNKNOWN_TICKER` (ticker not in `MARKET_TICKERS` whitelist).

### Prompt files

`config/prompts/regime_v1.txt`, `screener_v1.txt`, `decision_v1.txt` — loaded at call time by `brain.py`. The `decision_v1.txt` prompt embeds the same Guardian thresholds in natural language; keep them in sync if you change `config.py` limits.

### Synthetic data flow

When Kite and yfinance both fail or return < 60 rows, `DataLayer` stamps `is_synthetic=True` on that ticker's snapshot. The mock Brain screener sets `risk_flag="synthetic_data"` and lowers confidence; `trade_decision` HOLDs when all candidates are synthetic. Real LLM mode receives the flag in the prompt payload.

### Kite Connect security model

`KiteDataClient` (`kite_client.py`) is the **only** place in the codebase that imports `kiteconnect`. Key constraints enforced at construction time:

- The underlying `KiteConnect` object is stored in a name-mangled attribute (`__kite`) — inaccessible from outside the class without deliberate introspection.
- Only three public methods exist: `fetch_historical`, `fetch_quote`, `ping`.
- A `__getattr__` guard raises `AttributeError` for any unknown attribute access.
- An assertion at startup checks that none of the 8 forbidden order methods (`place_order`, `cancel_order`, etc.) are reachable on the class.
- `PaperExecutor` never imports `kiteconnect` and is completely isolated from Kite credentials.

### Daily trade count reset

`storage.maybe_reset_daily_trade_count()` is called at the top of every `Orchestrator.run_cycle()`. It reads `trade_reset_date` from `MetaState`, compares to today's IST date, and zeroes `trade_count_today` when the date has changed. No manual DB intervention is required across trading days.

### Database

SQLite at `./trading_bot.db`. Delete it to reset portfolio to `INITIAL_CAPITAL`. Schema is created by `init_db()` (called in every `main.py` entry point). There is no migration tooling — drop and recreate.

### Test suite (43 tests)

| File | Coverage |
|---|---|
| `test_guardian.py` | All 9 Guardian rules including UNKNOWN_TICKER and trading window |
| `test_executor.py` | Buy/sell accounting, idempotency, `update_last_prices`, edge cases |
| `test_data_layer.py` | Real/synthetic fallback, per-ticker isolation, price band, determinism |
| `test_brain_mock.py` | Regime-gated HOLDs (TRENDING_DOWN, HIGH_VOLATILITY), BUY in safe regimes |
| `test_storage.py` | Daily trade count reset fires on new IST date, skipped on same date |
| `test_backtest.py` | Backtest metrics smoke test |
