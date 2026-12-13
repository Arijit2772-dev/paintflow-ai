"""Groq free-tier provider for the copilot (open models, OpenAI-compatible tool calling).

Same system prompt, tools, validation and trace as the Claude loop in agent.py.
Groq's free plan allows about 8K tokens a minute, so requests here are kept small:
compact JSON tool results, a lower size cap, and fewer steps. When the limit is hit,
the router falls back to offline mode and says why.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import openai
from sqlalchemy.orm import Session

from app.config import get_simulation_date_str
from app.services.copilot.agent import (
    SYSTEM_PROMPT,
    CopilotUnavailable,
    _history_messages,
    _summarize,
    transfer_widget,
)
from app.services.copilot.tools import TOOL_DEFINITIONS, ToolError, run_tool

logger = logging.getLogger("paintflow.copilot")

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
MAX_STEPS = 5
MAX_RESULT_CHARS = 3000

OPENAI_TOOLS = [
    {"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["input_schema"],
    }}
    for t in TOOL_DEFINITIONS
]


def groq_enabled() -> bool:
    return bool(os.getenv("GROQ_API_KEY"))


def _client() -> openai.OpenAI:
    return openai.OpenAI(api_key=os.getenv("GROQ_API_KEY"), base_url=GROQ_BASE_URL,
                         timeout=45.0, max_retries=1)


def _compact(result: dict) -> str:
    text = json.dumps(result, default=str, separators=(",", ":"), ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + '..."(truncated: ask for fewer rows with a smaller limit)"'
    return text


def run_agent_groq(db: Session, message: str, history: list[dict], client: Any | None = None) -> dict:
    """Answer one user message with a Groq-hosted model. Returns {text, ui_widget, trace, mode, model}."""
    client = client or _client()
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}] + _history_messages(history) + [
        {"role": "user", "content": f"(Today's date in the app: {get_simulation_date_str()})\n\n{message}"}
    ]
    trace: list[dict] = []
    proposal: dict | None = None

    for _ in range(MAX_STEPS):
        try:
            response = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
                tools=OPENAI_TOOLS,
                tool_choice="auto",
                max_completion_tokens=2048,
                reasoning_effort="low",
            )
        except openai.AuthenticationError as e:
            logger.error("Groq auth failed: %s", e)
            raise CopilotUnavailable("The AI service rejected the server's API key.") from e
        except openai.RateLimitError as e:
            raise CopilotUnavailable("The free AI quota is used up for now. Try again in a minute.") from e
        except openai.APIConnectionError as e:   # includes timeouts
            raise CopilotUnavailable("Could not reach the AI service.") from e
        except openai.APIStatusError as e:
            logger.error("Groq API error %s: %s", e.status_code, e)
            raise CopilotUnavailable(f"The AI service returned an error ({e.status_code}).") from e

        choice = response.choices[0]
        msg = choice.message
        calls = msg.tool_calls or []
        if calls:
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [{"id": c.id, "type": "function",
                                "function": {"name": c.function.name, "arguments": c.function.arguments}}
                               for c in calls],
            })
            for call in calls:
                name = call.function.name
                try:
                    args = json.loads(call.function.arguments or "{}")
                    if not isinstance(args, dict):
                        raise ToolError("Tool arguments must be a JSON object.")
                except json.JSONDecodeError:
                    args = {}
                    err: Exception | None = ToolError("Tool arguments were not valid JSON.")
                else:
                    err = None
                entry = {"tool": name, "input": args}
                try:
                    if err:
                        raise err
                    result = run_tool(db, name, args)
                    content = _compact(result)
                    entry.update(ok=True, summary=_summarize(name, result))
                    if name == "propose_transfer":
                        proposal = result
                except ToolError as e:
                    content = f"Error: {e}"
                    entry.update(ok=False, summary=str(e))
                except Exception:
                    logger.exception("Copilot tool %s failed", name)
                    content = "Error: internal error running this tool."
                    entry.update(ok=False, summary="internal error")
                trace.append(entry)
                # Groq rejects a `name` field on messages, so tool results carry only the call id.
                messages.append({"role": "tool", "tool_call_id": call.id, "content": content})
            continue

        text = (msg.content or "").strip()
        if choice.finish_reason == "length":
            text += "\n\n(Answer cut off. Ask a narrower question.)"
        return _result(text or "I don't have an answer for that.", proposal, trace)

    return _result("That needed more steps than I'm allowed. Try a more specific question, for example one "
                   "shade or one warehouse.", proposal, trace)


def _result(text: str, proposal: dict | None, trace: list[dict]) -> dict:
    return {"text": text, "ui_widget": transfer_widget(proposal), "trace": trace,
            "mode": "ai", "model": GROQ_MODEL, "provider": "groq"}
