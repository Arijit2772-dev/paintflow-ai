import threading
import time
from collections import defaultdict, deque
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.middleware.auth import require_admin
from app.models.user import User
from app.services.copilot.agent import MODEL, CopilotUnavailable, ai_enabled, run_agent
from app.services.copilot.agent_groq import GROQ_MODEL, groq_enabled, run_agent_groq
from app.services.copilot.offline import run_offline

router = APIRouter()

# AI calls cost money, so each admin gets a fixed number per hour (offline answers are free).
AI_REQUESTS_PER_HOUR = 30
_calls: dict[int, deque] = defaultdict(deque)
_lock = threading.Lock()


def _take_ai_slot(user_id: int) -> bool:
    now = time.monotonic()
    with _lock:
        q = _calls[user_id]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= AI_REQUESTS_PER_HOUR:
            return False
        q.append(now)
        return True


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=10)


def _provider():
    """Claude if an Anthropic key is set, else Groq's free tier, else None (offline mode)."""
    if ai_enabled():
        return "anthropic", MODEL, run_agent
    if groq_enabled():
        return "groq", GROQ_MODEL, run_agent_groq
    return None, None, None


@router.get("/status")
def copilot_status(user: User = Depends(require_admin)):
    provider, model, _ = _provider()
    return {"mode": "ai" if provider else "offline", "provider": provider, "model": model}


@router.post("/chat")
def chat(request: ChatRequest, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Answer an inventory question from live data. Sync on purpose: FastAPI runs it in a thread pool."""
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Message is empty.")
    provider, _, run = _provider()
    if not provider:
        return run_offline(db, message)
    if not _take_ai_slot(user.id):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"AI copilot limit reached ({AI_REQUESTS_PER_HOUR} questions an hour).")
    try:
        return run(db, message, [t.model_dump() for t in request.history])
    except CopilotUnavailable as e:
        # Still answer from live data, and say why the AI was not used.
        result = run_offline(db, message)
        result["notice"] = f"{e} Answered in offline mode instead."
        return result
