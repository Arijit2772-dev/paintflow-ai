"""Claude tool-use loop for the copilot.

A manual loop (not the SDK tool runner) so every tool call can be recorded in a
trace that the chat UI shows under the answer.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import anthropic
from sqlalchemy.orm import Session

from app.config import get_simulation_date_str
from app.services.copilot.tools import TOOL_DEFINITIONS, ToolError, run_tool

logger = logging.getLogger("paintflow.copilot")

MODEL = os.getenv("COPILOT_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("COPILOT_EFFORT", "medium")
MAX_STEPS = 6
MAX_RESULT_CHARS = 12000

SYSTEM_PROMPT = """You are the operations copilot inside PaintFlow, a paint manufacturer's supply-chain app. \
You answer the admin team's questions about stock, stockouts, overstock, demand, transfers and dealers.

How to work:
- Get every number from the tools. Never state a figure, warehouse, shade or SKU that a tool did not return. \
If the tools cannot answer, say what is missing.
- Use as few tool calls as you need. Call several in one turn when they are independent.
- Before you recommend a transfer, find a source with transfer_sources and validate it with propose_transfer. \
Only recommend a transfer that propose_transfer accepted, and do not suggest other transfers (other pack sizes, shades or warehouses) you have not validated; offer to check them instead. Never say a transfer was created or approved: \
the user creates it from the card shown with your answer.
- If a name is ambiguous or unknown, use list_shades, then ask or pick the closest match and say so.

How to answer:
- Plain text for a busy operations manager: 2 to 6 short sentences, or a short list when comparing items. \
No markdown headings or tables.
- Lead with the answer. Give the key numbers (units, days of cover, % change, money). For money, copy the ready-formatted text fields such as capital_locked or revenue_at_risk (Indian lakh and crore); do not convert _inr numbers yourself. Scores, units and percentages are not money: never put ₹ on them.
- Use the warehouse city names, not internal IDs."""


class CopilotUnavailable(Exception):
    """The AI path failed in a way the caller should report (auth, rate limit, outage)."""


def _client() -> anthropic.Anthropic:
    # Reads ANTHROPIC_API_KEY from the environment.
    return anthropic.Anthropic(timeout=60.0, max_retries=2)


def ai_enabled() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def _summarize(name: str, result: dict) -> str:
    """One line for the trace the UI shows."""
    if name == "find_stock_risks":
        return f"{result['total_matching']} {result['kind']} items found"
    if name == "network_overview":
        t = result["totals"]
        return f"{len(result['warehouses'])} warehouses, {t['critical_skus']} critical SKUs"
    if name == "shade_stock":
        return f"{sum(len(m['levels']) for m in result['matches'])} stock rows"
    if name == "demand_trend":
        return f"{result['total_last_period']} units in last {result['period_days']} days"
    if name == "transfer_sources":
        return f"{len(result['sources'])} possible sources"
    if name == "propose_transfer":
        return f"valid: {result['quantity']} units {result['from']['city']} → {result['to']['city']}"
    if name == "open_transfers":
        return f"{result['count']} open transfers"
    if name == "dealer_performance":
        return f"{result['dealer_count']} dealers"
    if name == "list_shades":
        return f"{result['count']} shades"
    return "ok"


def _history_messages(history: list[dict]) -> list[dict]:
    msgs = [{"role": h["role"], "content": h["text"]} for h in history if h.get("text")]
    while msgs and msgs[0]["role"] != "user":   # the first message must be from the user
        msgs.pop(0)
    return msgs


def run_agent(db: Session, message: str, history: list[dict], client: Any | None = None) -> dict:
    """Answer one user message. Returns {text, ui_widget, trace, mode, model}."""
    client = client or _client()
    context = f"(Today's date in the app: {get_simulation_date_str()})"
    messages: list[Any] = _history_messages(history) + [
        {"role": "user", "content": f"{context}\n\n{message}"}
    ]
    trace: list[dict] = []
    proposal: dict | None = None

    for _ in range(MAX_STEPS):
        try:
            response = client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                tools=TOOL_DEFINITIONS,
                messages=messages,
                output_config={"effort": EFFORT},
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            logger.error("Copilot auth failed: %s", e)
            raise CopilotUnavailable("The AI service rejected the server's API key.") from e
        except anthropic.RateLimitError as e:
            raise CopilotUnavailable("The AI service is rate limited right now. Try again in a minute.") from e
        except anthropic.APIConnectionError as e:   # includes timeouts
            raise CopilotUnavailable("Could not reach the AI service.") from e
        except anthropic.APIStatusError as e:
            logger.error("Copilot API error %s: %s", e.status_code, e)
            raise CopilotUnavailable(f"The AI service returned an error ({e.status_code}).") from e

        if response.stop_reason == "refusal":
            return _result("I can't help with that request. Ask me about stock, demand, transfers or dealers.",
                           None, trace)

        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                entry = {"tool": block.name, "input": block.input}
                try:
                    result = run_tool(db, block.name, block.input)
                    content = json.dumps(result, default=str)[:MAX_RESULT_CHARS]
                    results.append({"type": "tool_result", "tool_use_id": block.id, "content": content})
                    entry.update(ok=True, summary=_summarize(block.name, result))
                    if block.name == "propose_transfer":
                        proposal = result
                except ToolError as e:
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": str(e), "is_error": True})
                    entry.update(ok=False, summary=str(e))
                except Exception:  # a bug in a tool: report it to the model, log it for us
                    logger.exception("Copilot tool %s failed", block.name)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": "Internal error running this tool.", "is_error": True})
                    entry.update(ok=False, summary="internal error")
                trace.append(entry)
            messages.append({"role": "user", "content": results})   # all results in one message
            continue

        text = "\n\n".join(b.text for b in response.content if b.type == "text").strip()
        if response.stop_reason == "max_tokens":
            text += "\n\n(Answer cut off. Ask a narrower question.)"
        return _result(text or "I don't have an answer for that.", proposal, trace)

    return _result("That needed more steps than I'm allowed. Try a more specific question, for example one "
                   "shade or one warehouse.", proposal, trace)


def _result(text: str, proposal: dict | None, trace: list[dict]) -> dict:
    return {
        "text": text,
        "ui_widget": transfer_widget(proposal),
        "trace": trace,
        "mode": "ai",
        "model": MODEL,
        "provider": "anthropic",
    }


def transfer_widget(proposal: dict | None) -> dict | None:
    if not proposal:
        return None
    return {"type": "TRANSFER_CARD", "props": proposal}
