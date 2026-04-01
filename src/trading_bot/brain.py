from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from trading_bot.config import settings
from trading_bot.domain import ActionType, MarketRegime, SignalIntent, TradeDecision

logger = logging.getLogger(__name__)

_PROMPTS_DIR = Path(__file__).parent.parent.parent / "config" / "prompts"


def _load_prompt(name: str) -> str:
    path = _PROMPTS_DIR / name
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    logger.warning("Prompt file %s not found, using inline fallback.", path)
    return ""


class RegimeResponse(BaseModel):
    regime: MarketRegime
    confidence: int
    key_factors: list[str]
    suggested_posture: str
    one_line_summary: str


class Brain:
    def __init__(self) -> None:
        self.prompt_version = "v1"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def classify_regime(self, market_context: dict[str, Any]) -> RegimeResponse:
        if settings.use_mock_llm:
            return RegimeResponse(
                regime=MarketRegime.RANGE_BOUND,
                confidence=6,
                key_factors=["Mixed returns", "Moderate volatility", "No broad trend"],
                suggested_posture="moderate",
                one_line_summary="Market appears range-bound with selective opportunities.",
            )
        system_prompt = _load_prompt("regime_v1.txt")
        payload = self._call_openrouter([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(market_context)},
        ])
        return self._parse_and_validate(payload, RegimeResponse)

    def screen_stocks(self, candidates: list[dict[str, Any]], posture: str) -> list[dict[str, Any]]:
        if settings.use_mock_llm:
            ranked = []
            for c in candidates:
                # Synthetic flag lowers confidence to reflect data quality
                confidence_penalty = 2 if c.get("is_synthetic") else 0
                rating = 4 if c["ret5"] > 0 and c["rsi"] < 65 else 1
                ranked.append({
                    "ticker": c["ticker"],
                    "rating": rating,
                    "confidence": max(1, 7 - confidence_penalty),
                    "direction": "LONG",
                    "reasoning": (
                        "[SYNTHETIC DATA] Simulated signal — not real market data."
                        if c.get("is_synthetic")
                        else "Momentum and trend alignment support a cautious long bias."
                    ),
                    "key_signal": "ret5",
                    "risk_flag": "synthetic_data" if c.get("is_synthetic") else "none",
                })
            return sorted(ranked, key=lambda x: x["rating"], reverse=True)
        system_prompt = _load_prompt("screener_v1.txt")
        payload = self._call_openrouter([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps({"posture": posture, "candidates": candidates})},
        ])
        return self._parse_and_validate(payload, list)

    def trade_decision(
        self,
        top_candidates: list[dict[str, Any]],
        cash: float,
        holdings: list[dict[str, Any]],
        regime: str,
    ) -> TradeDecision:
        if settings.use_mock_llm:
            # Respect regime in mock mode — mirrors the real prompt's hard rules.
            _defensive = {MarketRegime.TRENDING_DOWN.value, MarketRegime.HIGH_VOLATILITY.value}
            if regime in _defensive:
                reason = f"Regime {regime} requires defensive posture — holding cash."
                return TradeDecision(
                    actions=[SignalIntent(type=ActionType.HOLD, ticker="CASH", quantity=0, reasoning=reason, conviction=10)],
                    overall_reasoning=reason,
                    cash_after_actions=cash,
                )
            all_synthetic = all(c.get("risk_flag") == "synthetic_data" for c in top_candidates)
            if not top_candidates or top_candidates[0]["rating"] < 3 or all_synthetic:
                reason = (
                    "All data is synthetic — holding cash until real market data is available."
                    if all_synthetic
                    else "No high-conviction setup detected. Holding cash."
                )
                return TradeDecision(
                    actions=[SignalIntent(type=ActionType.HOLD, ticker="CASH", quantity=0, reasoning=reason, conviction=10)],
                    overall_reasoning=reason,
                    cash_after_actions=cash,
                )
            top = top_candidates[0]
            price = max(top.get("price", 1.0), 0.01)
            qty = max(1, int((cash * 0.3) / price))
            return TradeDecision(
                actions=[
                    SignalIntent(
                        type=ActionType.BUY,
                        ticker=top["ticker"],
                        quantity=qty,
                        target_price=round(price * 1.08, 2),
                        stop_loss_price=round(price * 0.93, 2),
                        reasoning=top["reasoning"],
                        conviction=max(7, int(top.get("confidence", 7))),
                    )
                ],
                overall_reasoning=f"Buying highest-rated stock in {regime} regime.",
                cash_after_actions=max(0.0, cash - qty * price),
            )
        system_prompt = _load_prompt("decision_v1.txt")
        payload = self._call_openrouter([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps({
                "top_candidates": top_candidates,
                "cash": cash,
                "holdings": holdings,
                "regime": regime,
            })},
        ])
        return self._parse_and_validate(payload, TradeDecision)

    def generate_journal(self, summary: dict[str, Any]) -> str:
        if settings.use_mock_llm:
            executed = summary.get("executed", [])
            buys = [e for e in executed if e.get("intent", {}).get("type") == "BUY" and e.get("result") == "PLACED"]
            rejects = [e for e in executed if e.get("result") == "REJECTED"]
            portfolio = summary.get("portfolio", {})
            parts = [
                f"Paper trading session completed in {summary.get('regime', {}).get('regime', 'UNKNOWN')} regime.",
                f"Cash: ₹{portfolio.get('cash', 0):.2f} | Total: ₹{portfolio.get('total_value', 0):.2f}.",
            ]
            if buys:
                parts.append(f"Executed {len(buys)} buy order(s): {', '.join(e['intent']['ticker'] for e in buys)}.")
            if rejects:
                parts.append(f"Guardian rejected {len(rejects)} order(s).")
            if not buys and not rejects:
                parts.append("No trades executed. Guardian rules kept exposure conservative.")
            return " ".join(parts)
        payload = self._call_openrouter([
            {"role": "system", "content": (
                "You are a trading journal writer for an Indian equity paper-trading bot. "
                "Write a concise 3-5 sentence daily journal entry summarising the session, "
                "what the bot did, why, and what to watch tomorrow. Plain text, no markdown."
            )},
            {"role": "user", "content": json.dumps(summary)},
        ])
        return payload.get("choices", [{}])[0].get("message", {}).get("content", "")

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _call_openrouter(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        try:
            with httpx.Client(
                timeout=30.0,
                headers={
                    "Authorization": f"Bearer {settings.openrouter_api_key}",
                    "User-Agent": settings.user_agent,
                },
            ) as client:
                response = client.post(
                    f"{settings.openrouter_base_url}/chat/completions",
                    json={"model": settings.openrouter_model, "temperature": 0.1, "messages": messages},
                )
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            logger.error(
                "OpenRouter HTTP error %s for model %s: %s",
                exc.response.status_code,
                settings.openrouter_model,
                exc.response.text[:300],
            )
            raise
        except httpx.RequestError as exc:
            logger.error("OpenRouter request failed: %s", exc)
            raise

    def _parse_and_validate(self, payload: dict[str, Any], schema: Any) -> Any:
        """Parse LLM JSON response and validate against schema.  Retries ONCE with a
        repair prompt if the first parse fails.  Raises on second failure."""
        content = payload.get("choices", [{}])[0].get("message", {}).get("content", "")
        try:
            return self._coerce(content, schema)
        except (json.JSONDecodeError, ValidationError, TypeError, KeyError) as first_err:
            logger.warning("LLM response failed validation (%s). Attempting repair retry.", first_err)

        # Single repair attempt — ask the model to fix its own output.
        try:
            repair_payload = self._call_openrouter([
                {"role": "system", "content": "Return ONLY valid JSON, no markdown fences, no commentary."},
                {"role": "user", "content": f"Fix this malformed JSON:\n{content}"},
            ])
            repaired_content = repair_payload.get("choices", [{}])[0].get("message", {}).get("content", "")
            return self._coerce(repaired_content, schema)
        except (json.JSONDecodeError, ValidationError, TypeError, KeyError) as second_err:
            logger.error("LLM repair retry also failed: %s", second_err)
            raise ValueError(f"LLM returned unparseable output after retry: {second_err}") from second_err

    @staticmethod
    def _coerce(content: str, schema: Any) -> Any:
        parsed = json.loads(content) if isinstance(content, str) else content
        if hasattr(schema, "model_validate"):
            return schema.model_validate(parsed)
        return parsed
