from __future__ import annotations

import argparse
import time

import uvicorn

from trading_bot.config import settings
from trading_bot.logging_utils import AuditLogger
from trading_bot.orchestrator import Orchestrator
from trading_bot.storage import init_db


def run_once() -> None:
    init_db()
    orchestrator = Orchestrator()
    result = orchestrator.run_cycle()
    import json, sys
    output = json.dumps(result, indent=2, ensure_ascii=False, default=str)
    sys.stdout.buffer.write((output + "\n").encode("utf-8", errors="replace"))


def run_scheduler(interval_seconds: int = 3600) -> None:
    init_db()
    orchestrator = Orchestrator()
    audit = AuditLogger()
    audit.system({"message": "Scheduler started", "interval_seconds": interval_seconds})
    while True:
        orchestrator.run_cycle()
        time.sleep(interval_seconds)


def run_dashboard() -> None:
    init_db()
    uvicorn.run("trading_bot.dashboard:app", host="127.0.0.1", port=8000, reload=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AI trading bot")
    parser.add_argument("--mode", choices=["once", "scheduler", "dashboard"], default="once")
    parser.add_argument("--interval-seconds", type=int, default=3600)
    args = parser.parse_args()
    if args.mode == "once":
        run_once()
    elif args.mode == "scheduler":
        run_scheduler(interval_seconds=args.interval_seconds)
    else:
        run_dashboard()
