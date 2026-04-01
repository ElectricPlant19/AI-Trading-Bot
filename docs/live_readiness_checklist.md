# Live Readiness Checklist

- Paper mode stable for at least 10 consecutive sessions.
- Kill switch tested and verified.
- Guardian rules hash generated and validated at startup.
- Idempotency checks prevent duplicate executions.
- Prompt/model versions logged per decision.
- Security audit clean (`pip-audit`).
- Dashboard protected (localhost-only or authenticated reverse proxy).
- Manual recovery runbook documented.
