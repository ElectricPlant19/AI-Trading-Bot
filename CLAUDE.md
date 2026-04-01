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
| `data_layer.py` | Fetches OHLCV from yfinance, computes RSI/SMA/MACD via `ta`. Falls back to deterministic synthetic snapshots per-ticker (flagged `is_synthetic=True`) when yfinance fails. |
| `brain.py` | Calls OpenRouter (`USE_MOCK_LLM=true` by default). Four methods: `classify_regime` → `screen_stocks` → `trade_decision` → `generate_journal`. Prompts loaded from `config/prompts/*.txt`. One repair-retry on malformed JSON, then raises. |
| `guardian.py` | Pure deterministic rule engine. Validates a `SignalIntent` against the current `PortfolioState`. Returns `RiskDecision(approved, reasons)`. **Never modified to relax rules without explicit instruction.** |
| `executor.py` | `PaperExecutor` — SQLite-backed virtual fills. Idempotency key = SHA-256 of `type:ticker:qty:price:date`. |
| `orchestrator.py` | Runs the full cycle: fetch → regime → screen → decide → validate → execute → journal. Snapshots portfolio **once** before the intent loop to keep risk checks consistent. |
| `dashboard.py` | FastAPI + HTMX + Tailwind CDN. Five HTMX fragments auto-refresh: status bar, portfolio, Brain panel, activity log, controls. All DB/user values HTML-escaped via `html.escape()`. |
| `logging_utils.py` | `AuditLogger` appends newline-delimited JSON to `logs/audit.log`. Every cycle event is logged here. |
| `storage.py` | SQLAlchemy models: `Holding`, `OrderRecord`, `MetaState`. `init_db()` seeds cash on first run. |

### Configuration

All settings live in `config.py` (`pydantic-settings`). `.env` overrides defaults. Key settings:

- `USE_MOCK_LLM=true` — no real API calls; deterministic mock responses
- `MARKET_TICKERS` — comma-separated NSE tickers; must be in ₹10–200 range for ₹1,000 capital
- `PAPER_IGNORE_MARKET_HOURS=true` — skips IST trading-window check so test runs work any time
- `KILL_SWITCH_PATH=./KILL_SWITCH` — Guardian blocks all trades if this file exists

### Guardian rules (non-negotiable)

`MAX_POSITION_EXCEEDED` (40%), `MIN_CASH_RESERVE_BREACH` (20% must stay liquid), `MAX_TRADES_REACHED` (2/day), `LOW_CONVICTION` (<7/10), `DAILY_LOSS_LIMIT_BREACH` (5%), `BLOCKED_TRADING_WINDOW` (IST, bypassed by `paper_ignore_market_hours`), `MISSING_PRICE` (no fill or target price), `KILL_SWITCH_ACTIVE`.

### Prompt files

`config/prompts/regime_v1.txt`, `screener_v1.txt`, `decision_v1.txt` — loaded at call time by `brain.py`. The `decision_v1.txt` prompt embeds the same Guardian thresholds in natural language; keep them in sync if you change `config.py` limits.

### Synthetic data flow

When yfinance rate-limits or returns < 60 rows, `DataLayer` stamps `is_synthetic=True` on that ticker's snapshot. The mock Brain screener sets `risk_flag="synthetic_data"` and lowers confidence; `trade_decision` HOLDs when all candidates are synthetic. Real LLM mode receives the flag in the prompt payload.

### Database

SQLite at `./trading_bot.db`. Delete it to reset portfolio to `INITIAL_CAPITAL`. Schema is created by `init_db()` (called in every `main.py` entry point). There is no migration tooling — drop and recreate.
