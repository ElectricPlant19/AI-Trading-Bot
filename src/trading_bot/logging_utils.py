from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from trading_bot.domain import AuditEvent, EventType


class AuditLogger:
    def __init__(self, path: str = "logs/audit.log") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, event: AuditEvent) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(event.model_dump_json() + "\n")

    def system(self, details: dict) -> None:
        event = AuditEvent(
            timestamp=datetime.now(timezone.utc),
            event_type=EventType.SYSTEM,
            component="system",
            details=details,
        )
        self.log(event)

    def read_recent(self, limit: int = 50) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text(encoding="utf-8").strip().splitlines()
        return [json.loads(line) for line in lines[-limit:] if line.strip()]
