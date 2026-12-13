"""Copilot: read-only tools, offline answers, the Claude tool-use loop (with a fake client), and the API.

The fixture builds a small network whose numbers can be checked by hand:
Pune sells 40 units/day of Bridal Red 4L and holds 20 (0.5 days of cover), with
100 units already inbound from Chennai. Mumbai holds 3,000 (reorder point 100).
For 30 days of cover Pune needs 30 x 40 - 20 - 100 = 1,080 more units.
"""
import json
from datetime import timedelta
from types import SimpleNamespace

import anthropic
import httpx
import httpx2
import openai
import pytest
from fastapi.testclient import TestClient

from app.config import get_simulation_date
from app.database import SessionLocal
from app.main import app
from app.models import (
    SKU, Dealer, InventoryLevel, InventoryTransfer, Product, Region, SalesHistory, Shade, Warehouse,
)
from app.models.user import User
from app.routers import copilot as copilot_router
from app.services.auth_service import create_access_token, hash_password
from app.services.copilot import agent
from app.services.copilot import agent_groq
from app.services.copilot.agent import CopilotUnavailable, run_agent
from app.services.copilot.agent_groq import run_agent_groq
from app.services.copilot.offline import run_offline
from app.services.copilot.tools import ToolError, run_tool

client = TestClient(app)


@pytest.fixture(scope="module")
def net():
    db = SessionLocal()
    west, south = Region(name="West", states="[]"), Region(name="South", states="[]")
    db.add_all([west, south]); db.flush()

    def wh(code, city, region):
        w = Warehouse(name=f"{city} Depot", code=code, region_id=region.id, city=city, state="X",
                      latitude=0, longitude=0, capacity_litres=100000)
        db.add(w); db.flush(); return w
    pune, mumbai, chennai = wh("T-PUN", "Pune", west), wh("T-MUM", "Mumbai", west), wh("T-CHE", "Chennai", south)

    product = Product(name="Test Emulsion", category="Interior Wall", sub_category="Premium",
                      base_type="Water-based", finish="Matt", sizes_available='["1L","4L"]', price_per_litre=100)
    db.add(product); db.flush()

    def shade(code, name):
        s = Shade(product_id=product.id, shade_code=code, shade_name=name, hex_color="#ff0000",
                  rgb_r=255, rgb_g=0, rgb_b=0, shade_family="Reds")
        db.add(s); db.flush(); return s
    red, mist = shade("T-RD", "Bridal Red"), shade("T-OM", "Ocean Mist")

    def sku(s, size, code):
        k = SKU(shade_id=s.id, size=size, sku_code=code, unit_cost=200, mrp=400)
        db.add(k); db.flush(); return k
    red4, red1, mist4 = sku(red, "4L", "T-BR-4L"), sku(red, "1L", "T-BR-1L"), sku(mist, "4L", "T-OM-4L")

    def level(w, k, stock, cover, reorder=50):
        db.add(InventoryLevel(warehouse_id=w.id, sku_id=k.id, current_stock=stock,
                              days_of_cover=cover, reorder_point=reorder))
    level(pune, red4, 20, 0.5)
    level(mumbai, red4, 3000, 150, reorder=100)
    level(chennai, red4, 300, 30, reorder=100)
    level(pune, red1, 500, 20); level(mumbai, red1, 400, 20); level(chennai, red1, 100, 5)
    level(pune, mist4, 1000, 200); level(mumbai, mist4, 200, 10); level(chennai, mist4, 50, 2)

    db.add(InventoryTransfer(from_warehouse_id=chennai.id, to_warehouse_id=pune.id, sku_id=red4.id,
                             quantity=100, status="PENDING", reason="test"))
    today = get_simulation_date()
    for d in range(1, 61):   # 20/day for the last 30 days, 10/day for the 30 before: +100%
        db.add(SalesHistory(sku_id=red4.id, region_id=west.id, date=today - timedelta(days=d - 1),
                            quantity_sold=20 if d <= 30 else 10, revenue=0))
    for name, score in (("Good Paints", 80), ("Slow Paints", 30)):
        db.add(Dealer(name=name, code=f"T-{name[:4]}", region_id=west.id, warehouse_id=pune.id, city="Pune",
                      state="MH", latitude=0, longitude=0, tier="Gold", performance_score=score))
    dealer_user = User(email="dealer@copilot.test", password_hash=hash_password("x" * 12),
                       full_name="Dealer", role="dealer")
    db.add(dealer_user)
    db.commit()
    ids = SimpleNamespace(red4=red4.id, pune=pune.id, mumbai=mumbai.id, dealer_user=dealer_user.id)
    yield SimpleNamespace(db=db, ids=ids)
    db.close()


def _headers(role="admin"):
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.role == role, User.is_active == True).first()
        return {"Authorization": f"Bearer {create_access_token(u.id, u.role)}"}
    finally:
        db.close()


# ─────────────────────────── tools ───────────────────────────

def test_stockout_risks_most_urgent_first_and_filtered(net):
    r = run_tool(net.db, "find_stock_risks", {"kind": "stockout", "warehouse": "Pune"})
    assert r["total_matching"] == 1
    item = r["items"][0]
    assert (item["sku_code"], item["stock_units"], item["days_of_cover"], item["est_daily_demand"]) == \
        ("T-BR-4L", 20, 0.5, 40.0)
    south = run_tool(net.db, "find_stock_risks", {"kind": "stockout", "region": "south"})
    assert {i["warehouse"] for i in south["items"]} == {"Chennai"}
    assert [i["days_of_cover"] for i in south["items"]] == [2.0, 5.0]


def test_overstock_reports_capital_locked(net):
    r = run_tool(net.db, "find_stock_risks", {"kind": "overstock", "shade": "ocean mist"})
    assert r["total_matching"] == 1
    assert r["items"][0]["capital_locked_inr"] == 1000 * 200


@pytest.mark.parametrize("name,args,msg", [
    ("find_stock_risks", {"kind": "stockout", "region": "Atlantis"}, "Unknown region"),
    ("find_stock_risks", {"kind": "stockout", "warehouse": "Mars"}, "Unknown warehouse"),
    ("shade_stock", {"shade": "Purple Rain"}, "No shade matches"),
    ("find_stock_risks", {"kind": "stockout", "limit": 500}, "Invalid input"),
    ("find_stock_risks", {"kind": "everything"}, "Invalid input"),
    ("drop_tables", {}, "Unknown tool"),
])
def test_bad_tool_input_raises_tool_error(net, name, args, msg):
    with pytest.raises(ToolError, match=msg):
        run_tool(net.db, name, args)


def test_transfer_sources_counts_inbound_and_ranks_full_cover_first(net):
    r = run_tool(net.db, "transfer_sources", {"sku_code": "T-BR-4L", "to_warehouse": "Pune"})
    assert r["destination"]["already_inbound_units"] == 100
    assert r["destination"]["units_needed_for_target_cover"] == 1080
    first, second = r["sources"][0], r["sources"][1]
    assert (first["warehouse"], first["spare_above_reorder_point"], first["can_cover_full_need"]) == \
        ("Mumbai", 2900, True)
    assert (second["warehouse"], second["can_cover_full_need"]) == ("Chennai", False)


def test_propose_transfer_validates_and_writes_nothing(net):
    before = net.db.query(InventoryTransfer).count()
    with pytest.raises(ToolError, match="can spare at most 200"):
        run_tool(net.db, "propose_transfer", {"sku_code": "T-BR-4L", "from_warehouse": "Chennai",
                                              "to_warehouse": "Pune", "quantity": 201})
    with pytest.raises(ToolError, match="same warehouse"):
        run_tool(net.db, "propose_transfer", {"sku_code": "T-BR-4L", "from_warehouse": "Pune",
                                              "to_warehouse": "T-PUN", "quantity": 5})
    p = run_tool(net.db, "propose_transfer", {"sku_code": "T-BR-4L", "from_warehouse": "T-MUM",
                                              "to_warehouse": "Pune", "quantity": 1080})
    assert p["to"]["cover_after"] == 27.5                  # (20 + 1080) / 40
    assert p["to"]["cover_after_incl_inbound"] == 30.0     # (20 + 1080 + 100) / 40
    assert p["from"]["stock_after"] == 1920
    assert net.db.query(InventoryTransfer).count() == before


def test_demand_trend_compares_periods(net):
    r = run_tool(net.db, "demand_trend", {"shade": "Bridal Red", "days": 30})
    assert (r["total_last_period"], r["total_previous_period"], r["total_change_pct"]) == (600, 300, 100.0)


def test_dealer_performance_top_and_bottom(net):
    r = run_tool(net.db, "dealer_performance", {"region": "West", "limit": 1})
    assert r["top"][0]["name"] == "Good Paints" and r["bottom"][0]["name"] == "Slow Paints"


# ─────────────────────────── offline mode ───────────────────────────

def test_offline_answers_shade_question_with_validated_transfer(net):
    r = run_offline(net.db, "Why is Bridal Red 4L low in Pune?")
    assert r["mode"] == "offline"
    props = r["ui_widget"]["props"]
    assert (props["sku_code"], props["quantity"], props["from"]["city"], props["to"]["city"]) == \
        ("T-BR-4L", 1080, "Mumbai", "Pune")
    assert "100 units of the 4L pack are already in open transfers" in r["text"]
    assert "+100.0%" in r["text"]
    assert [t["tool"] for t in r["trace"]] == ["shade_stock", "demand_trend", "transfer_sources", "propose_transfer"]


def test_offline_says_when_it_does_not_know_a_place(net):
    r = run_offline(net.db, "stockouts in Atlantis")
    assert r["text"].startswith('I don\'t know a warehouse or region called "Atlantis"')


def test_money_is_preformatted_in_indian_units(net):
    from app.services.copilot.tools import inr
    assert (inr(8_923_200), inr(17_200_000), inr(85_000)) == ("₹89.2 lakh", "₹1.72 crore", "₹85,000")
    item = run_tool(net.db, "find_stock_risks", {"kind": "overstock"})["items"][0]
    assert item["capital_locked"] == inr(item["capital_locked_inr"])
    assert run_tool(net.db, "network_overview", {})["totals"]["revenue_at_risk"].startswith("₹")


def test_offline_formats_rupees_in_indian_units(net):
    r = run_offline(net.db, "overstock in Pune")
    assert "₹2.0 lakh locked" in r["text"]


# ─────────────────────────── agent loop (fake Claude) ───────────────────────────

def _block(**kw):
    return SimpleNamespace(**kw)


class FakeClaude:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _resp(stop, *content):
    return SimpleNamespace(stop_reason=stop, content=list(content))


def test_agent_runs_parallel_tools_and_returns_trace_and_card(net):
    fake = FakeClaude([
        _resp("tool_use",
              _block(type="thinking", thinking=""),
              _block(type="tool_use", id="t1", name="find_stock_risks", input={"kind": "stockout", "warehouse": "Pune"}),
              _block(type="tool_use", id="t2", name="propose_transfer",
                     input={"sku_code": "T-BR-4L", "from_warehouse": "Mumbai", "to_warehouse": "Pune", "quantity": 1080})),
        _resp("end_turn", _block(type="text", text="Move 1,080 units from Mumbai to Pune.")),
    ])
    out = run_agent(net.db, "What should I do about Pune?", [{"role": "assistant", "text": "hi"}], client=fake)

    assert out["text"] == "Move 1,080 units from Mumbai to Pune." and out["mode"] == "ai"
    assert [(t["tool"], t["ok"]) for t in out["trace"]] == [("find_stock_risks", True), ("propose_transfer", True)]
    assert out["ui_widget"]["props"]["quantity"] == 1080
    first, second = fake.calls
    assert first["model"] == agent.MODEL and first["fallbacks"] == "default"
    assert first["betas"] == ["server-side-fallback-2026-07-01"]
    assert first["messages"][0]["role"] == "user"            # leading assistant turn dropped
    results = second["messages"][-1]
    assert results["role"] == "user" and [r["tool_use_id"] for r in results["content"]] == ["t1", "t2"]


def test_agent_sends_tool_errors_back_to_claude(net):
    fake = FakeClaude([
        _resp("tool_use", _block(type="tool_use", id="t1", name="shade_stock", input={"shade": "Purple Rain"})),
        _resp("end_turn", _block(type="text", text="I couldn't find that shade.")),
    ])
    out = run_agent(net.db, "Purple Rain stock?", [], client=fake)
    result = fake.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "No shade matches" in result["content"]
    assert out["trace"][0]["ok"] is False and out["ui_widget"] is None


def test_agent_handles_refusal_and_step_limit(net):
    out = run_agent(net.db, "x", [], client=FakeClaude([_resp("refusal")]))
    assert out["text"].startswith("I can't help with that")
    loop = _resp("tool_use", _block(type="tool_use", id="t", name="open_transfers", input={}))
    out = run_agent(net.db, "x", [], client=FakeClaude([loop] * agent.MAX_STEPS))
    assert "more steps than I'm allowed" in out["text"] and len(out["trace"]) == agent.MAX_STEPS


def test_agent_maps_api_failures_to_unavailable(net):
    err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    with pytest.raises(CopilotUnavailable, match="Could not reach"):
        run_agent(net.db, "x", [], client=FakeClaude([err]))


# ─────────────────────────── HTTP API ───────────────────────────

def test_chat_requires_admin(net):
    assert client.post("/api/copilot/chat", json={"message": "hi"}).status_code == 401
    dealer = {"Authorization": f"Bearer {create_access_token(net.ids.dealer_user, 'dealer')}"}
    assert client.post("/api/copilot/chat", json={"message": "hi"}, headers=dealer).status_code == 403


def test_chat_validates_input(net):
    h = _headers()
    assert client.post("/api/copilot/chat", json={"message": "x" * 1001}, headers=h).status_code == 422
    assert client.post("/api/copilot/chat", json={"message": "   "}, headers=h).status_code == 422


def test_offline_mode_without_api_key(net, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    h = _headers()
    assert client.get("/api/copilot/status", headers=h).json() == {"mode": "offline", "provider": None, "model": None}
    r = client.post("/api/copilot/chat", json={"message": "stockouts in Pune"}, headers=h).json()
    assert r["mode"] == "offline" and "T-BR-4L" not in r["text"] and "Bridal Red 4L in Pune" in r["text"]


def test_ai_failure_falls_back_to_offline_with_notice(net, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    def boom(*a, **k):
        raise CopilotUnavailable("The AI service rejected the server's API key.")
    monkeypatch.setattr(copilot_router, "run_agent", boom)
    r = client.post("/api/copilot/chat", json={"message": "stockouts in Pune"}, headers=_headers()).json()
    assert r["mode"] == "offline" and r["notice"].startswith("The AI service rejected")


def test_ai_requests_are_rate_limited_per_user(net, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(copilot_router, "AI_REQUESTS_PER_HOUR", 2)
    monkeypatch.setattr(copilot_router, "_calls", copilot_router.defaultdict(copilot_router.deque))
    monkeypatch.setattr(copilot_router, "run_agent",
                        lambda db, m, h: {"text": "ok", "ui_widget": None, "trace": [], "mode": "ai", "model": "m"})
    h = _headers()
    codes = [client.post("/api/copilot/chat", json={"message": "hi"}, headers=h).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_offline_moves_on_to_the_pack_still_short_after_inbound(net):
    # 4L has 100 inbound (0.5 -> 3 days); 1L in Pune is at 20 days. Ask without a size: pick 4L.
    r = run_offline(net.db, "Why is Bridal Red low in Pune?")
    assert r["ui_widget"]["props"]["sku_code"] == "T-BR-4L"
    rows = run_tool(net.db, "shade_stock", {"shade": "Bridal Red"})["matches"][0]["levels"]
    pune4 = next(x for x in rows if x["warehouse"] == "Pune" and x["size"] == "4L")
    assert (pune4["inbound_units"], pune4["cover_incl_inbound"]) == (100, 3.0)


# ─────────────────────────── Groq (free tier, OpenAI-style tool calls) ───────────────────────────

class FakeGroq:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})   # snapshot: the loop appends later
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _call(id, name, args):
    return SimpleNamespace(id=id, type="function",
                           function=SimpleNamespace(name=name, arguments=args if isinstance(args, str) else json.dumps(args)))


def _gresp(finish, content=None, calls=None):
    msg = SimpleNamespace(content=content, tool_calls=calls)
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish, message=msg)])


def test_groq_agent_runs_tools_and_returns_trace_and_card(net):
    fake = FakeGroq([
        _gresp("tool_calls", calls=[_call("c1", "find_stock_risks", {"kind": "stockout", "warehouse": "Pune"})]),
        _gresp("tool_calls", calls=[_call("c2", "propose_transfer", {"sku_code": "T-BR-4L", "from_warehouse": "Mumbai",
                                                                     "to_warehouse": "Pune", "quantity": 1080})]),
        _gresp("stop", content="Move 1,080 units from Mumbai to Pune."),
    ])
    out = run_agent_groq(net.db, "What should I do about Pune?", [{"role": "assistant", "text": "hi"}], client=fake)

    assert out["text"] == "Move 1,080 units from Mumbai to Pune."
    assert out["mode"] == "ai" and out["provider"] == "groq" and out["model"] == agent_groq.GROQ_MODEL
    assert [(t["tool"], t["ok"]) for t in out["trace"]] == [("find_stock_risks", True), ("propose_transfer", True)]
    assert out["ui_widget"]["props"]["quantity"] == 1080
    first = fake.calls[0]
    assert first["tools"][0]["type"] == "function" and first["tool_choice"] == "auto"
    assert [m["role"] for m in first["messages"]] == ["system", "user"]      # leading assistant turn dropped
    last = fake.calls[2]["messages"]
    assert [m["role"] for m in last] == ["system", "user", "assistant", "tool", "assistant", "tool"]
    assert last[-2]["tool_calls"][0]["id"] == "c2"
    assert last[-1] == {"role": "tool", "tool_call_id": "c2", "content": last[-1]["content"]}
    assert '"quantity":1080' in last[-1]["content"]


def test_groq_agent_reports_bad_arguments_and_tool_errors(net):
    fake = FakeGroq([
        _gresp("tool_calls", calls=[_call("c1", "shade_stock", "{not json"),
                                    _call("c2", "shade_stock", {"shade": "Purple Rain"})]),
        _gresp("stop", content="I couldn't find that shade."),
    ])
    out = run_agent_groq(net.db, "Purple Rain stock?", [], client=fake)
    tool_msgs = [m for m in fake.calls[1]["messages"] if m["role"] == "tool"]
    assert tool_msgs[0]["content"] == "Error: Tool arguments were not valid JSON."
    assert "No shade matches" in tool_msgs[1]["content"]
    assert [t["ok"] for t in out["trace"]] == [False, False] and out["ui_widget"] is None


def test_groq_agent_step_limit_and_cut_off_answer(net):
    loop = _gresp("tool_calls", calls=[_call("c", "open_transfers", {})])
    out = run_agent_groq(net.db, "x", [], client=FakeGroq([loop] * agent_groq.MAX_STEPS))
    assert "more steps than I'm allowed" in out["text"] and len(out["trace"]) == agent_groq.MAX_STEPS
    out = run_agent_groq(net.db, "x", [], client=FakeGroq([_gresp("length", content="Partial")]))
    assert out["text"].startswith("Partial") and "cut off" in out["text"]


@pytest.mark.parametrize("err,msg", [
    (openai.RateLimitError("rate", response=httpx.Response(429, request=httpx.Request("POST", "https://x")), body=None),
     "free AI quota"),
    (openai.APIConnectionError(request=httpx.Request("POST", "https://x")), "Could not reach"),
    (openai.AuthenticationError("bad", response=httpx.Response(401, request=httpx.Request("POST", "https://x")), body=None),
     "rejected the server's API key"),
])
def test_groq_agent_maps_api_failures_to_unavailable(net, err, msg):
    with pytest.raises(CopilotUnavailable, match=msg):
        run_agent_groq(net.db, "x", [], client=FakeGroq([err]))


def test_groq_tool_results_are_compact_and_capped(net):
    text = agent_groq._compact({"rows": [{"a": "x" * 100}] * 100})
    assert len(text) < agent_groq.MAX_RESULT_CHARS + 100 and "truncated" in text and ": " not in text[:50]


def test_provider_order_claude_then_groq_then_offline(net, monkeypatch):
    h = _headers()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    assert client.get("/api/copilot/status", headers=h).json() == {
        "mode": "ai", "provider": "groq", "model": agent_groq.GROQ_MODEL}
    monkeypatch.setattr(copilot_router, "run_agent_groq",
                        lambda db, m, hist: {"text": "from groq", "ui_widget": None, "trace": [], "mode": "ai"})
    assert client.post("/api/copilot/chat", json={"message": "hi"}, headers=h).json()["text"] == "from groq"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert client.get("/api/copilot/status", headers=h).json()["provider"] == "anthropic"


def test_groq_quota_error_falls_back_to_offline_with_notice(net, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    monkeypatch.setattr(copilot_router, "_calls", copilot_router.defaultdict(copilot_router.deque))

    def quota(*a, **k):
        raise CopilotUnavailable("The free AI quota is used up for now. Try again in a minute.")
    monkeypatch.setattr(copilot_router, "run_agent_groq", quota)
    r = client.post("/api/copilot/chat", json={"message": "stockouts in Pune"}, headers=_headers()).json()
    assert r["mode"] == "offline" and r["notice"].startswith("The free AI quota") and "Bridal Red 4L in Pune" in r["text"]
