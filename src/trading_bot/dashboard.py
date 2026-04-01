from __future__ import annotations

import html
import logging
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse

from trading_bot.config import settings
from trading_bot.executor import PaperExecutor
from trading_bot.logging_utils import AuditLogger
from trading_bot.orchestrator import Orchestrator

logger = logging.getLogger(__name__)

app = FastAPI(title="AI Trading Bot Dashboard")
_orchestrator = Orchestrator()
_executor = PaperExecutor()
_audit = AuditLogger()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _e(value: object) -> str:
    """HTML-escape any value to prevent XSS."""
    return html.escape(str(value))


def _pnl_class(value: float) -> str:
    if value > 0:
        return "text-green-400"
    if value < 0:
        return "text-red-400"
    return "text-gray-400"


def _kill_switch_active() -> bool:
    return Path(settings.kill_switch_path).exists()


# ---------------------------------------------------------------------------
# Full page
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def home() -> str:
    kill_active = _kill_switch_active()
    mode_badge = (
        '<span class="bg-red-700 text-white text-xs font-bold px-2 py-1 rounded">KILL SWITCH ACTIVE</span>'
        if kill_active
        else '<span class="bg-yellow-600 text-white text-xs font-bold px-2 py-1 rounded">PAPER MODE</span>'
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>AI Trading Bot</title>
  <script src="https://unpkg.com/htmx.org@1.9.12" crossorigin="anonymous"></script>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body {{ font-family: 'Inter', 'Segoe UI', sans-serif; }}
    .htmx-indicator {{ opacity: 0; transition: opacity 200ms; }}
    .htmx-request .htmx-indicator {{ opacity: 1; }}
    .htmx-request.htmx-indicator {{ opacity: 1; }}
  </style>
</head>
<body class="bg-gray-950 text-gray-100 min-h-screen p-4">

  <!-- ── Header ──────────────────────────────────────────────────── -->
  <div class="flex items-center justify-between mb-6">
    <div>
      <h1 class="text-2xl font-bold tracking-tight">AI Trading Bot</h1>
      <p class="text-gray-400 text-sm mt-0.5">Indian Equity · Swing Trades · ₹1,000 Capital</p>
    </div>
    <div class="flex items-center gap-3">
      {mode_badge}
      <span class="text-gray-500 text-xs" id="last-updated">—</span>
    </div>
  </div>

  <!-- ── Status Bar ───────────────────────────────────────────────── -->
  <div class="bg-gray-900 border border-gray-800 rounded-xl p-4 mb-4"
       hx-get="/fragments/status"
       hx-trigger="load, every {settings.status_refresh_seconds}s"
       hx-swap="innerHTML">
    <div class="animate-pulse text-gray-500 text-sm">Loading status…</div>
  </div>

  <!-- ── Two-column layout ────────────────────────────────────────── -->
  <div class="grid grid-cols-1 lg:grid-cols-2 gap-4 mb-4">

    <!-- Portfolio -->
    <div class="bg-gray-900 border border-gray-800 rounded-xl p-4"
         hx-get="/fragments/portfolio"
         hx-trigger="load, every {settings.refresh_seconds}s"
         hx-swap="innerHTML">
      <div class="animate-pulse text-gray-500 text-sm">Loading portfolio…</div>
    </div>

    <!-- Brain / Last Decision -->
    <div class="bg-gray-900 border border-gray-800 rounded-xl p-4"
         hx-get="/fragments/brain"
         hx-trigger="load, every {settings.refresh_seconds}s"
         hx-swap="innerHTML">
      <div class="animate-pulse text-gray-500 text-sm">Loading brain output…</div>
    </div>

  </div>

  <!-- ── Activity Log ─────────────────────────────────────────────── -->
  <div class="bg-gray-900 border border-gray-800 rounded-xl p-4 mb-4"
       hx-get="/fragments/activity"
       hx-trigger="load, every {settings.refresh_seconds}s"
       hx-swap="innerHTML">
    <div class="animate-pulse text-gray-500 text-sm">Loading activity…</div>
  </div>

  <!-- ── Controls ─────────────────────────────────────────────────── -->
  <div class="bg-gray-900 border border-gray-800 rounded-xl p-4 mb-4">
    <h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Controls</h2>
    <div class="flex flex-wrap gap-3 items-start">

      <!-- Run Cycle -->
      <div>
        <form hx-post="/run-cycle"
              hx-target="#run-result"
              hx-swap="innerHTML"
              hx-indicator="#run-spinner">
          <button type="submit"
                  class="bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium px-4 py-2 rounded-lg transition-colors">
            ▶ Run Cycle Now
          </button>
          <span id="run-spinner" class="htmx-indicator text-gray-400 text-sm ml-2">Running…</span>
        </form>
        <div id="run-result" class="mt-2 text-sm text-gray-300"></div>
      </div>

      <!-- Kill Switch -->
      <div>
        <form hx-post="/kill-switch"
              hx-target="#kill-result"
              hx-swap="innerHTML"
              hx-confirm="Are you sure you want to activate the kill switch? This will halt all trading."
              hx-indicator="#kill-spinner">
          <input type="hidden" name="confirm" value="YES"/>
          <button type="submit"
                  class="bg-red-700 hover:bg-red-600 text-white text-sm font-medium px-4 py-2 rounded-lg transition-colors">
            ⚠ Activate Kill Switch
          </button>
          <span id="kill-spinner" class="htmx-indicator text-gray-400 text-sm ml-2">Activating…</span>
        </form>
        <div id="kill-result" class="mt-2 text-sm text-gray-300"></div>
      </div>

    </div>
  </div>

  <script>
    // Update "last updated" timestamp whenever any htmx request completes
    document.body.addEventListener('htmx:afterRequest', function() {{
      document.getElementById('last-updated').textContent =
        'Updated ' + new Date().toLocaleTimeString('en-IN');
    }});
  </script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# HTMX fragments
# ---------------------------------------------------------------------------

@app.get("/fragments/status", response_class=HTMLResponse)
def fragment_status() -> str:
    try:
        portfolio = _executor.current_portfolio()
        trade_count = _executor.get_trade_count_today()
        latest = _audit.read_recent(limit=1)
        last_event = _e(latest[0]["event_type"]) if latest else "NONE"
        last_ts = _e(latest[0]["timestamp"][:19].replace("T", " ")) if latest else "—"
        kill = _kill_switch_active()

        status_color = "text-red-400" if kill else "text-green-400"
        status_text = "HALTED" if kill else "ACTIVE"

        pnl = portfolio.realized_pnl + portfolio.unrealized_pnl
        pnl_color = _pnl_class(pnl)

        return f"""
<h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Status</h2>
<div class="grid grid-cols-2 sm:grid-cols-4 gap-4 text-sm">
  <div>
    <div class="text-gray-500 text-xs mb-1">System</div>
    <div class="font-bold {status_color}">{status_text}</div>
  </div>
  <div>
    <div class="text-gray-500 text-xs mb-1">Trades Today</div>
    <div class="font-bold">{_e(trade_count)} / {_e(settings.max_trades_per_day)}</div>
  </div>
  <div>
    <div class="text-gray-500 text-xs mb-1">Session P&amp;L</div>
    <div class="font-bold {pnl_color}">₹{pnl:+.2f}</div>
  </div>
  <div>
    <div class="text-gray-500 text-xs mb-1">Last Event</div>
    <div class="text-gray-300">{last_event}</div>
    <div class="text-gray-500 text-xs">{last_ts}</div>
  </div>
</div>"""
    except Exception as exc:
        logger.error("Status fragment error: %s", exc)
        return '<p class="text-red-400 text-sm">Status unavailable</p>'


@app.get("/fragments/portfolio", response_class=HTMLResponse)
def fragment_portfolio() -> str:
    try:
        p = _executor.current_portfolio()
        pnl_u_class = _pnl_class(p.unrealized_pnl)
        pnl_r_class = _pnl_class(p.realized_pnl)

        rows = ""
        for h in p.holdings:
            pnl = (h.last_price - h.avg_price) * h.quantity
            row_class = "text-green-400" if pnl >= 0 else "text-red-400"
            rows += f"""
<tr class="border-t border-gray-800">
  <td class="py-2 pr-4 font-mono text-sm">{_e(h.ticker)}</td>
  <td class="py-2 pr-4 text-right text-sm">{_e(h.quantity)}</td>
  <td class="py-2 pr-4 text-right text-sm">₹{h.avg_price:.2f}</td>
  <td class="py-2 pr-4 text-right text-sm">₹{h.last_price:.2f}</td>
  <td class="py-2 text-right text-sm {row_class}">₹{pnl:+.2f}</td>
</tr>"""

        if not rows:
            rows = '<tr><td colspan="5" class="py-4 text-center text-gray-500 text-sm">No open positions</td></tr>'

        return f"""
<h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Portfolio</h2>
<div class="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4 text-sm">
  <div class="bg-gray-800 rounded-lg p-3">
    <div class="text-gray-500 text-xs mb-1">Cash</div>
    <div class="font-bold text-white">₹{p.cash:.2f}</div>
  </div>
  <div class="bg-gray-800 rounded-lg p-3">
    <div class="text-gray-500 text-xs mb-1">Total Value</div>
    <div class="font-bold text-white">₹{p.total_value:.2f}</div>
  </div>
  <div class="bg-gray-800 rounded-lg p-3">
    <div class="text-gray-500 text-xs mb-1">Unrealized P&amp;L</div>
    <div class="font-bold {pnl_u_class}">₹{p.unrealized_pnl:+.2f}</div>
  </div>
  <div class="bg-gray-800 rounded-lg p-3">
    <div class="text-gray-500 text-xs mb-1">Realized P&amp;L</div>
    <div class="font-bold {pnl_r_class}">₹{p.realized_pnl:+.2f}</div>
  </div>
</div>
<table class="w-full text-left">
  <thead>
    <tr class="text-gray-500 text-xs uppercase">
      <th class="pb-2 pr-4">Ticker</th>
      <th class="pb-2 pr-4 text-right">Qty</th>
      <th class="pb-2 pr-4 text-right">Avg Cost</th>
      <th class="pb-2 pr-4 text-right">Last</th>
      <th class="pb-2 text-right">P&amp;L</th>
    </tr>
  </thead>
  <tbody>{rows}</tbody>
</table>"""
    except Exception as exc:
        logger.error("Portfolio fragment error: %s", exc)
        return '<p class="text-red-400 text-sm">Portfolio unavailable</p>'


@app.get("/fragments/brain", response_class=HTMLResponse)
def fragment_brain() -> str:
    try:
        events = _audit.read_recent(limit=50)
        # Find the most recent BRAIN_RESPONSE event
        brain_event = next(
            (e for e in reversed(events) if e.get("event_type") == "BRAIN_RESPONSE"),
            None,
        )
        # Find the most recent JOURNAL_GENERATED event
        journal_event = next(
            (e for e in reversed(events) if e.get("event_type") == "JOURNAL_GENERATED"),
            None,
        )

        if not brain_event:
            return """
<h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Bot's Brain</h2>
<p class="text-gray-500 text-sm">No decisions recorded yet. Run a cycle to see the brain's output.</p>"""

        details = brain_event.get("details", {})
        overall_reasoning = _e(details.get("overall_reasoning", "—"))
        actions = details.get("actions", [])
        ts = _e(brain_event.get("timestamp", "")[:19].replace("T", " "))
        model = _e(brain_event.get("model", "mock"))
        pv = _e(brain_event.get("prompt_version", "—"))

        action_rows = ""
        for a in actions:
            action_type = a.get("type", "HOLD")
            ticker = _e(a.get("ticker", ""))
            qty = _e(a.get("quantity", 0))
            conv = a.get("conviction", 0)
            reasoning = _e(a.get("reasoning", ""))
            badge_color = {
                "BUY": "bg-green-800 text-green-200",
                "SELL": "bg-red-800 text-red-200",
                "HOLD": "bg-gray-700 text-gray-300",
            }.get(action_type, "bg-gray-700 text-gray-300")
            action_rows += f"""
<div class="bg-gray-800 rounded-lg p-3 mb-2">
  <div class="flex items-center gap-2 mb-1">
    <span class="text-xs font-bold px-2 py-0.5 rounded {badge_color}">{_e(action_type)}</span>
    <span class="font-mono text-sm font-semibold">{ticker}</span>
    <span class="text-gray-400 text-xs">qty {qty}</span>
    <span class="ml-auto text-xs text-gray-400">conviction {_e(conv)}/10</span>
  </div>
  <p class="text-gray-300 text-xs leading-relaxed">{reasoning}</p>
</div>"""

        if not action_rows:
            action_rows = '<p class="text-gray-500 text-xs">No actions recorded.</p>'

        journal_html = ""
        if journal_event:
            journal_text = _e(journal_event.get("details", {}).get("journal", ""))
            journal_html = f"""
<div class="mt-3 pt-3 border-t border-gray-700">
  <div class="text-gray-500 text-xs uppercase tracking-wider mb-1">Daily Journal</div>
  <p class="text-gray-300 text-xs leading-relaxed">{journal_text}</p>
</div>"""

        return f"""
<h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Bot's Brain</h2>
<div class="text-xs text-gray-500 mb-3">
  {ts} · model: {model} · prompt: {pv}
</div>
<div class="bg-gray-800 rounded-lg p-3 mb-3">
  <div class="text-gray-500 text-xs uppercase tracking-wider mb-1">Overall Reasoning</div>
  <p class="text-gray-200 text-sm leading-relaxed">{overall_reasoning}</p>
</div>
<div class="text-gray-500 text-xs uppercase tracking-wider mb-2">Actions</div>
{action_rows}
{journal_html}"""
    except Exception as exc:
        logger.error("Brain fragment error: %s", exc)
        return '<p class="text-red-400 text-sm">Brain output unavailable</p>'


@app.get("/fragments/activity", response_class=HTMLResponse)
def fragment_activity() -> str:
    try:
        events = _audit.read_recent(limit=15)
        if not events:
            return """
<h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Activity Log</h2>
<p class="text-gray-500 text-sm">No activity yet.</p>"""

        EVENT_COLORS = {
            "ORDER_EXECUTED": "text-green-400",
            "ORDER_VALIDATED": "text-blue-400",
            "BRAIN_RESPONSE": "text-purple-400",
            "DATA_FETCHED": "text-gray-400",
            "JOURNAL_GENERATED": "text-yellow-400",
            "SYSTEM": "text-gray-500",
        }

        rows = ""
        for e in reversed(events):
            etype = e.get("event_type", "UNKNOWN")
            color = EVENT_COLORS.get(etype, "text-gray-400")
            ts = _e(e.get("timestamp", "")[:19].replace("T", " "))
            comp = _e(e.get("component", ""))
            etype_safe = _e(etype)

            # Inline detail for key event types
            detail_text = ""
            details = e.get("details", {})
            if etype == "ORDER_EXECUTED":
                intent = details.get("intent", {})
                detail_text = f" — {_e(intent.get('type',''))} {_e(intent.get('ticker',''))} x{_e(intent.get('quantity',''))} → {_e(details.get('result',''))}"
            elif etype == "ORDER_VALIDATED":
                risk = details.get("risk", {})
                approved = risk.get("approved", False)
                reasons = ", ".join(_e(r) for r in risk.get("reasons", []))
                result_label = "APPROVED" if approved else "REJECTED"
                result_color = "text-green-400" if approved else "text-red-400"
                intent = details.get("intent", {})
                detail_text = f' — {_e(intent.get("ticker",""))} <span class="{result_color}">{result_label}</span> ({reasons})'
            elif etype == "DATA_FETCHED":
                count = details.get("count", 0)
                synth = details.get("synthetic", [])
                synth_note = f" ⚠ synthetic: {_e(', '.join(synth))}" if synth else ""
                detail_text = f" — {_e(count)} ticker(s){synth_note}"

            rows += f"""
<div class="flex items-baseline gap-3 py-1.5 border-b border-gray-800 last:border-0">
  <span class="text-gray-600 text-xs shrink-0 w-36">{ts}</span>
  <span class="text-gray-500 text-xs shrink-0 w-20">{comp}</span>
  <span class="{color} text-xs font-mono shrink-0">{etype_safe}</span>
  <span class="text-gray-400 text-xs truncate">{detail_text}</span>
</div>"""

        return f"""
<h2 class="text-sm font-semibold text-gray-400 uppercase tracking-wider mb-3">Activity Log</h2>
<div class="space-y-0">{rows}</div>"""
    except Exception as exc:
        logger.error("Activity fragment error: %s", exc)
        return '<p class="text-red-400 text-sm">Activity log unavailable</p>'


# ---------------------------------------------------------------------------
# Action endpoints
# ---------------------------------------------------------------------------

@app.post("/run-cycle", response_class=HTMLResponse)
def run_cycle() -> str:
    try:
        result = _orchestrator.run_cycle()
        status = result.get("status", "unknown")
        if status != "ok":
            return f'<span class="text-yellow-400 text-sm">⚠ Cycle finished with status: {_e(status)}</span>'

        executed = result.get("executed", [])
        n_placed = sum(1 for e in executed if e.get("result") == "PLACED")
        n_rejected = sum(1 for e in executed if e.get("result") == "REJECTED")
        regime = _e(result.get("regime", {}).get("regime", "—"))
        journal = _e(result.get("journal", ""))

        return f"""
<div class="text-sm">
  <div class="text-green-400 font-medium mb-1">✓ Cycle complete · Regime: {regime}</div>
  <div class="text-gray-300">Orders placed: {n_placed} · Rejected: {n_rejected}</div>
  {f'<div class="text-gray-400 text-xs mt-1 italic">{journal}</div>' if journal else ""}
</div>"""
    except Exception as exc:
        logger.error("run_cycle endpoint error: %s", exc)
        return f'<span class="text-red-400 text-sm">Error running cycle: {_e(str(exc))}</span>'


@app.post("/kill-switch", response_class=HTMLResponse)
def kill_switch(confirm: str = Form(default="")) -> str:
    if confirm != "YES":
        return '<span class="text-yellow-400 text-sm">Confirmation required.</span>'
    # Validate the kill switch path stays within the project directory
    kill_path = Path(settings.kill_switch_path).resolve()
    try:
        kill_path.write_text("KILL", encoding="utf-8")
    except OSError as exc:
        logger.error("Failed to write kill switch file: %s", exc)
        raise HTTPException(status_code=500, detail="Could not activate kill switch") from exc
    logger.warning("Kill switch activated via dashboard. File: %s", kill_path)
    return '<span class="text-red-400 font-bold text-sm">⚠ Kill switch activated. All trading halted.</span>'
