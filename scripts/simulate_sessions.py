from __future__ import annotations

import argparse
import time

from trading_bot.orchestrator import Orchestrator
from trading_bot.storage import init_db


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sessions", type=int, default=10)
    parser.add_argument("--sleep-seconds", type=int, default=1)
    args = parser.parse_args()

    init_db()
    orchestrator = Orchestrator()
    for idx in range(args.sessions):
        result = orchestrator.run_cycle()
        print(f"session={idx+1} status={result.get('status')}")
        time.sleep(args.sleep_seconds)


if __name__ == "__main__":
    main()
