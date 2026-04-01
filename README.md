# AI Trading Bot (Paper Trading First)

Three-layer architecture for Indian markets:
- Brain (LLM/OpenRouter)
- Guardian (deterministic risk engine)
- Executor (paper mode now, live adapter later)

## Quick start

1. Create virtual environment and install dependencies:
   - `python -m venv .venv`
   - `.venv\\Scripts\\activate`
   - `pip install -r requirements.txt`
2. Copy env file:
   - `copy .env.example .env`
3. Run one cycle:
   - `set PYTHONPATH=src`
   - `python -m trading_bot.main --mode once`
4. Start dashboard:
   - `python -m trading_bot.main --mode dashboard`
   - open `http://127.0.0.1:8000`

## Modes
- `once`: single orchestration cycle
- `scheduler`: periodic cycle runner
- `dashboard`: FastAPI + HTMX UI

## Safety defaults
- Paper trading only
- HOLD-by-default decision behavior
- Guardian checks for trade caps, position cap, cash reserve, conviction, blocked windows, daily loss
- Kill switch file at `./KILL_SWITCH`

## Validation and testing
- Run tests: `pytest`
- Run stability simulation: `python scripts/simulate_sessions.py --sessions 10`

## Notes
- No real broker orders are sent in current setup.
- Live execution is intentionally stubbed until readiness criteria are met.
