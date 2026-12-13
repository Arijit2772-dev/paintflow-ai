"""Offline copilot: used when no ANTHROPIC_API_KEY is configured.

It recognises a few kinds of question by keyword, runs the same read-only tools
the AI uses, and writes the answer from their results. Every number is real;
there is no language model involved, and the UI labels the answer as offline.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.models import Region, Shade, Warehouse
from app.services.copilot.agent import _summarize, transfer_widget
from app.services.copilot.tools import ToolError, run_tool

HELP = ("Offline mode answers questions like: \"stockouts in Pune\", \"why is Bridal Red low in Pune?\", "
        "\"overstock in the North\", \"demand trend for Ocean Blue\", \"open transfers\", \"top dealers in West\".")


def _inr(x: float) -> str:
    """Indian units: ₹1.72 crore, ₹40.3 lakh, ₹85,000."""
    if abs(x) >= 1e7:
        return f"₹{x / 1e7:.2f} crore"
    if abs(x) >= 1e5:
        return f"₹{x / 1e5:.1f} lakh"
    return f"₹{x:,.0f}"


def _find(message: str, names: list[str]) -> str | None:
    """Longest name that appears in the message as whole words."""
    msg = message.lower()
    for name in sorted(names, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name.lower())}\b", msg):
            return name
    return None


def _entities(db: Session, message: str) -> dict:
    whs = db.query(Warehouse).all()
    wh_names = [w.city for w in whs] + [w.code for w in whs]
    ent = {
        "shade": _find(message, [s.shade_name for s in db.query(Shade).all()]),
        "warehouse": _find(message, wh_names),
        "region": _find(message, [r.name for r in db.query(Region).all()]),
        "unknown_place": None,
        "size": None,
    }
    size = re.search(r"\b(1|4|10|20)\s?(?:l|litre|liter|ltr)s?\b", message.lower())
    if size:
        ent["size"] = f"{size.group(1)}L"
    if not ent["warehouse"] and not ent["region"]:
        # "stockouts in Atlantis": a capitalised place we don't know. Say so instead of ignoring it.
        m = re.search(r"\b(?:in|at|for)\s+(?:the\s+)?([A-Z][a-zA-Z]+)", message)
        if m and not (ent["shade"] and m.group(1).lower() in ent["shade"].lower()):
            ent["unknown_place"] = m.group(1)
    return ent


def _has(message: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", message) for w in words)


def run_offline(db: Session, message: str) -> dict:
    msg = message.lower()
    ent = _entities(db, message)
    trace: list[dict] = []

    def call(name: str, args: dict) -> dict:
        result = run_tool(db, name, args)
        trace.append({"tool": name, "input": args, "ok": True, "summary": _summarize(name, result)})
        return result

    try:
        if _has(msg, "overstock", "dead stock", "excess", "too much"):
            text = _overstock(call, ent)
            widget = None
        elif ent["shade"] and ent["warehouse"]:
            text, widget = _shade_at_warehouse(call, ent["shade"], ent["warehouse"], ent["size"])
        elif _has(msg, "trend", "demand", "selling", "sales", "sold"):
            text, widget = _trend(call, ent), None
        elif _has(msg, "transfer"):
            text, widget = _open_transfers(call), None
        elif _has(msg, "dealer"):
            text, widget = _dealers(call, ent), None
        elif ent["shade"]:
            text, widget = _shade_overview(call, ent["shade"]), None
        elif _has(msg, "stockout", "stock out", "shortage", "critical", "low", "run out", "running out", "risk"):
            text, widget = _stockouts(call, ent), None
        else:
            text, widget = _overview(call) + "\n\n" + HELP, None
    except ToolError as e:
        text, widget = f"{e}\n\n{HELP}", None

    if ent["unknown_place"]:
        text = (f"I don't know a warehouse or region called \"{ent['unknown_place']}\", so this covers "
                f"the whole network.\n\n{text}")
    return {"text": text, "ui_widget": widget, "trace": trace, "mode": "offline", "model": None}


def _where(ent: dict) -> str:
    if ent["warehouse"]:
        return f" in {ent['warehouse']}"
    if ent["region"]:
        return f" in the {ent['region']} region"
    return ""


def _stockouts(call, ent) -> str:
    r = call("find_stock_risks", {"kind": "stockout", "warehouse": ent["warehouse"],
                                  "region": None if ent["warehouse"] else ent["region"], "limit": 5})
    if not r["total_matching"]:
        return f"No items are under 7 days of cover{_where(ent)}."
    lines = [f"- {i['shade']} {i['size']} in {i['warehouse']}: {i['stock_units']} units, "
             f"{i['days_of_cover']} days of cover" for i in r["items"]]
    return (f"{r['total_matching']} items are under 7 days of cover{_where(ent)}. Most urgent:\n"
            + "\n".join(lines))


def _overstock(call, ent) -> str:
    r = call("find_stock_risks", {"kind": "overstock", "warehouse": ent["warehouse"],
                                  "region": None if ent["warehouse"] else ent["region"],
                                  "shade": ent["shade"], "limit": 5})
    if not r["total_matching"]:
        return f"Nothing is above 90 days of cover{_where(ent)}."
    locked = sum(i["capital_locked_inr"] for i in r["items"])
    lines = [f"- {i['shade']} {i['size']} in {i['warehouse']}: {i['stock_units']} units, "
             f"{i['days_of_cover']:.0f} days of cover, {_inr(i['capital_locked_inr'])} locked" for i in r["items"]]
    return (f"{r['total_matching']} items are above 90 days of cover{_where(ent)}. The worst 5 lock up "
            f"{_inr(locked)}:\n" + "\n".join(lines))


def _shade_at_warehouse(call, shade: str, warehouse: str, size: str | None = None):
    r = call("shade_stock", {"shade": shade, "size": size})
    m = r["matches"][0]
    here = [lv for lv in m["levels"] if warehouse.lower() in (lv["warehouse"].lower(), lv["warehouse_code"].lower())]
    if not here:
        return f"{warehouse} has no stock records for {m['shade']}{' ' + size if size else ''}.", None
    # Lowest cover first; on a tie, the pack that sells most units a day.
    # Lowest cover counting stock already on the way; on a tie, the pack that sells most units a day.
    worst = min(here, key=lambda lv: (lv["cover_incl_inbound"], -(lv["est_daily_demand"] or 0)))
    sizes = ", ".join(f"{lv['size']}: {lv['stock_units']} units ({lv['days_of_cover']} days)" for lv in
                      sorted(here, key=lambda lv: lv["days_of_cover"]))
    text = f"{m['shade']} in {worst['warehouse']}: {sizes}."
    if worst["days_of_cover"] >= 14:
        return text + " Stock looks healthy here.", None

    trend = call("demand_trend", {"shade": m["shade"], "region": worst["region"], "days": 30})
    if trend["total_change_pct"] is not None:
        text += (f" Sales of {m['shade']} in the {worst['region']} region were {trend['total_last_period']} units "
                 f"in the last 30 days, {trend['total_change_pct']:+.1f}% vs the 30 days before.")

    src = call("transfer_sources", {"sku_code": worst["sku_code"], "to_warehouse": worst["warehouse_code"]})
    need = src["destination"]["units_needed_for_target_cover"]
    inbound = src["destination"]["already_inbound_units"]
    if inbound:
        text += f" {inbound} units of the {worst['size']} pack are already in open transfers to {worst['warehouse']}."
    if not need:
        return text + " With those, it reaches 30 days of cover; no new transfer is needed.", None
    if not src["sources"]:
        return text + " No other warehouse has spare stock of this SKU above its reorder point.", None
    best = src["sources"][0]
    qty = min(need, best["spare_above_reorder_point"])
    if not best["can_cover_full_need"]:
        text += (f" No single warehouse can spare the {need} units needed for 30 days of cover; "
                 f"{best['warehouse']} has the most spare.")
    proposal = call("propose_transfer", {
        "sku_code": worst["sku_code"], "from_warehouse": best["warehouse_code"],
        "to_warehouse": worst["warehouse_code"], "quantity": qty,
        "reason": f"Restore {m['shade']} {worst['size']} cover in {worst['warehouse']}",
    })
    after = proposal["to"]["cover_after_incl_inbound"]
    with_inbound = " counting the units already on the way" if inbound else ""
    text += (f" {best['warehouse']} can spare {best['spare_above_reorder_point']} units of the {worst['size']} pack. "
             f"Moving {qty} would take {worst['warehouse']} to about {after} days of cover{with_inbound}.")
    return text, transfer_widget(proposal)


def _shade_overview(call, shade: str) -> str:
    m = call("shade_stock", {"shade": shade})["matches"][0]
    risky = [lv for lv in m["levels"] if lv["days_of_cover"] < 7]
    over = [lv for lv in m["levels"] if lv["days_of_cover"] > 90]
    text = (f"{m['shade']} is stocked as {len(m['levels'])} SKU-warehouse items: "
            f"{len(risky)} under 7 days of cover, {len(over)} over 90 days.")
    if risky:
        text += " Most urgent: " + "; ".join(
            f"{lv['size']} in {lv['warehouse']} ({lv['days_of_cover']} days)" for lv in risky[:3]) + "."
    return text


def _trend(call, ent) -> str:
    r = call("demand_trend", {"shade": ent["shade"], "region": ent["region"], "days": 30})
    what = r["shade"]
    if r["total_change_pct"] is None:
        return f"No sales of {what} in the previous 30 days to compare against."
    lines = [f"- {x['region']}: {x['units_last_period']} units"
             + (f" ({x['change_pct']:+.1f}%)" if x["change_pct"] is not None else "") for x in r["by_region"]]
    return (f"Sales of {what}{' in the ' + ent['region'] + ' region' if ent['region'] else ''}: "
            f"{r['total_last_period']} units in the "
            f"last 30 days, {r['total_change_pct']:+.1f}% vs the 30 days before.\n" + "\n".join(lines))


def _open_transfers(call) -> str:
    r = call("open_transfers", {})
    if not r["count"]:
        return "There are no pending, approved or in-transit transfers."
    lines = [f"- #{t['id']} {t['status'].lower()}: {t['quantity']} × {t['shade']} ({t['sku_code']}), "
             f"{t['from']} → {t['to']}" for t in r["transfers"][:6]]
    return f"{r['count']} open transfers:\n" + "\n".join(lines)


def _dealers(call, ent) -> str:
    r = call("dealer_performance", {"region": ent["region"], "limit": 3})
    top = "; ".join(f"{d['name']} ({d['city']}, {d['performance_score']:.0f})" for d in r["top"])
    text = f"Top dealers{' in ' + r['region'] if r['region'] != 'all' else ''} by performance score: {top}."
    if r["bottom"]:
        text += " Lowest: " + "; ".join(f"{d['name']} ({d['city']}, {d['performance_score']:.0f})"
                                        for d in r["bottom"]) + "."
    return text


def _overview(call) -> str:
    r = call("network_overview", {})
    t = r["totals"]
    worst = [w for w in r["warehouses"] if w["revenue_at_risk_inr"] > 0][:3]
    text = (f"Across {len(r['warehouses'])} warehouses: {t['critical_skus']} critical SKUs, "
            f"{t['overstock_skus']} overstocked, {_inr(t['revenue_at_risk_inr'])} of sales at risk in the next 7 days.")
    if worst:
        text += " Most at risk: " + ", ".join(f"{w['warehouse']} ({_inr(w['revenue_at_risk_inr'])})" for w in worst) + "."
    return text
