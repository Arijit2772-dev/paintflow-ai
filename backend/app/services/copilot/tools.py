"""Read-only tools the copilot uses to answer questions from live inventory data.

Every number the copilot shows comes from one of these functions. None of them
writes to the database: `propose_transfer` only validates a transfer and returns
a proposal; the admin creates it from the chat card through POST /api/admin/transfers.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_simulation_date
from app.models import (
    SKU,
    Dealer,
    InventoryLevel,
    InventoryTransfer,
    Region,
    SalesHistory,
    Shade,
    Warehouse,
)
from app.services.analytics_service import get_dealer_performance
from app.services.inventory_service import get_recommended_transfers, get_warehouse_map_data

STOCKOUT_DAYS = 7      # below this many days of cover, an item is at stockout risk
CRITICAL_DAYS = 3      # below this, critical (same threshold as the dashboard)
OVERSTOCK_DAYS = 90    # above this, overstocked / dead stock (same as the dashboard)
TARGET_DAYS = 30       # a transfer tops the destination up to about this much cover


def inr(x: float) -> str:
    """Indian units: ₹1.72 crore, ₹40.3 lakh, ₹85,000."""
    if abs(x) >= 1e7:
        return f"₹{x / 1e7:.2f} crore"
    if abs(x) >= 1e5:
        return f"₹{x / 1e5:.1f} lakh"
    return f"₹{x:,.0f}"


class ToolError(Exception):
    """A problem the model can fix (unknown name, bad quantity). Sent back as is_error."""


# ───────────────────────────── lookups ─────────────────────────────

def _regions(db: Session) -> dict[int, str]:
    return {r.id: r.name for r in db.query(Region).all()}


def _resolve_region(db: Session, name: str | None) -> Region | None:
    if not name:
        return None
    region = db.query(Region).filter(func.lower(Region.name) == name.strip().lower()).first()
    if not region:
        names = ", ".join(sorted(_regions(db).values()))
        raise ToolError(f"Unknown region '{name}'. Regions are: {names}.")
    return region


def _resolve_warehouse(db: Session, name: str | None) -> Warehouse | None:
    """Accept a warehouse code (WH-PUN-01), city (Pune) or full name."""
    if not name:
        return None
    key = name.strip().lower()
    for wh in db.query(Warehouse).all():
        if key in (wh.code.lower(), wh.city.lower(), wh.name.lower()):
            return wh
    cities = ", ".join(sorted(f"{w.city} ({w.code})" for w in db.query(Warehouse).all()))
    raise ToolError(f"Unknown warehouse '{name}'. Warehouses are: {cities}.")


def _resolve_shades(db: Session, name: str) -> list[Shade]:
    key = name.strip().lower()
    if not key:
        raise ToolError("Shade name is empty.")
    exact = db.query(Shade).filter(func.lower(Shade.shade_name) == key).all()
    if exact:
        return exact
    partial = db.query(Shade).filter(func.lower(Shade.shade_name).contains(key)).limit(5).all()
    if partial:
        return partial
    raise ToolError(f"No shade matches '{name}'. Use list_shades to see valid names.")


def _status(cover: float) -> str:
    if cover < CRITICAL_DAYS:
        return "critical"
    if cover < STOCKOUT_DAYS:
        return "at_risk"
    if cover < 14:
        return "low"
    if cover > OVERSTOCK_DAYS:
        return "overstocked"
    return "healthy"


def _daily_demand(level: InventoryLevel) -> float | None:
    """Same estimate the dashboard uses: stock / days of cover. Unknown when cover is 0."""
    if level.days_of_cover and level.days_of_cover > 0:
        return level.current_stock / level.days_of_cover
    return None


def _level_row(level: InventoryLevel, wh: Warehouse, sku: SKU, shade: Shade, regions: dict[int, str]) -> dict:
    demand = _daily_demand(level)
    return {
        "warehouse": wh.city,
        "warehouse_code": wh.code,
        "region": regions.get(wh.region_id, ""),
        "sku_code": sku.sku_code,
        "shade": shade.shade_name,
        "size": sku.size,
        "stock_units": level.current_stock,
        "reorder_point": level.reorder_point,
        "days_of_cover": round(level.days_of_cover, 1),
        "est_daily_demand": round(demand, 1) if demand is not None else None,
        "status": _status(level.days_of_cover),
    }


# ───────────────────────────── tool inputs ─────────────────────────────

class NoInput(BaseModel):
    pass


class StockRisksInput(BaseModel):
    kind: Literal["stockout", "overstock"]
    region: str | None = None
    warehouse: str | None = None
    shade: str | None = None
    limit: int = Field(default=10, ge=1, le=25)


class ShadeStockInput(BaseModel):
    shade: str = Field(min_length=1, max_length=80)
    size: Literal["1L", "4L", "10L", "20L"] | None = None


class DemandTrendInput(BaseModel):
    shade: str | None = None
    region: str | None = None
    days: int = Field(default=30, ge=7, le=90)


class TransferSourcesInput(BaseModel):
    sku_code: str = Field(min_length=1, max_length=60)
    to_warehouse: str = Field(min_length=1, max_length=60)


class ProposeTransferInput(BaseModel):
    sku_code: str = Field(min_length=1, max_length=60)
    from_warehouse: str = Field(min_length=1, max_length=60)
    to_warehouse: str = Field(min_length=1, max_length=60)
    quantity: int = Field(gt=0, le=100000)
    reason: str = Field(default="", max_length=200)


class DealerInput(BaseModel):
    region: str | None = None
    limit: int = Field(default=5, ge=1, le=15)


class ListShadesInput(BaseModel):
    family: str | None = None


# ───────────────────────────── tools ─────────────────────────────

def network_overview(db: Session, _: NoInput) -> dict:
    regions = {w.id: w.region_id for w in db.query(Warehouse).all()}
    names = _regions(db)
    rows = []
    for w in get_warehouse_map_data(db):
        rows.append({
            "warehouse": w["city"],
            "code": w["code"],
            "region": names.get(regions.get(w["id"]), ""),
            "status": w["status"],
            "critical_skus": w["critical_skus"],
            "low_skus": w["low_skus"],
            "overstock_skus": w["overstock_skus"],
            "capacity_used_pct": w["capacity_pct"],
            "revenue_at_risk_inr": w["revenue_at_risk"],
            "revenue_at_risk": inr(w["revenue_at_risk"]),
        })
    rows.sort(key=lambda r: -r["revenue_at_risk_inr"])
    return {
        "as_of": get_simulation_date().isoformat(),
        "warehouses": rows,
        "totals": {
            "critical_skus": sum(r["critical_skus"] for r in rows),
            "overstock_skus": sum(r["overstock_skus"] for r in rows),
            "revenue_at_risk_inr": round(sum(r["revenue_at_risk_inr"] for r in rows)),
            "revenue_at_risk": inr(sum(r["revenue_at_risk_inr"] for r in rows)),
        },
        "definitions": f"critical = under {CRITICAL_DAYS} days of cover; overstock = over {OVERSTOCK_DAYS} days; "
                       f"revenue at risk = estimated sales lost in the next {STOCKOUT_DAYS} days at MRP",
    }


def find_stock_risks(db: Session, args: StockRisksInput) -> dict:
    region = _resolve_region(db, args.region)
    wh = _resolve_warehouse(db, args.warehouse)
    q = (
        db.query(InventoryLevel, Warehouse, SKU, Shade)
        .join(Warehouse, Warehouse.id == InventoryLevel.warehouse_id)
        .join(SKU, SKU.id == InventoryLevel.sku_id)
        .join(Shade, Shade.id == SKU.shade_id)
    )
    if args.kind == "stockout":
        q = q.filter(InventoryLevel.days_of_cover < STOCKOUT_DAYS).order_by(InventoryLevel.days_of_cover.asc())
    else:
        q = q.filter(InventoryLevel.days_of_cover > OVERSTOCK_DAYS).order_by(InventoryLevel.days_of_cover.desc())
    if region:
        q = q.filter(Warehouse.region_id == region.id)
    if wh:
        q = q.filter(Warehouse.id == wh.id)
    if args.shade:
        q = q.filter(Shade.id.in_([s.id for s in _resolve_shades(db, args.shade)]))

    total = q.count()
    regions = _regions(db)
    rows = []
    for level, w, sku, shade in q.limit(args.limit).all():
        row = _level_row(level, w, sku, shade, regions)
        if args.kind == "overstock":
            row["capital_locked_inr"] = round(level.current_stock * sku.unit_cost)
            row["capital_locked"] = inr(row["capital_locked_inr"])
        rows.append(row)
    rule = f"days_of_cover < {STOCKOUT_DAYS}" if args.kind == "stockout" else f"days_of_cover > {OVERSTOCK_DAYS}"
    return {"kind": args.kind, "rule": rule, "total_matching": total, "showing": len(rows), "items": rows}


def _inbound_map(db: Session, shade_id: int) -> dict[tuple[int, int], int]:
    """(sku_id, warehouse_id) -> units of this shade already headed there in open transfers."""
    rows = (
        db.query(InventoryTransfer.sku_id, InventoryTransfer.to_warehouse_id, func.sum(InventoryTransfer.quantity))
        .join(SKU, SKU.id == InventoryTransfer.sku_id)
        .filter(SKU.shade_id == shade_id, InventoryTransfer.status.in_(["PENDING", "APPROVED", "IN_TRANSIT"]))
        .group_by(InventoryTransfer.sku_id, InventoryTransfer.to_warehouse_id)
        .all()
    )
    return {(sku_id, wh_id): int(qty) for sku_id, wh_id, qty in rows}


def shade_stock(db: Session, args: ShadeStockInput) -> dict:
    shades = _resolve_shades(db, args.shade)
    regions = _regions(db)
    out = []
    for shade in shades[:3]:
        q = (
            db.query(InventoryLevel, Warehouse, SKU)
            .join(Warehouse, Warehouse.id == InventoryLevel.warehouse_id)
            .join(SKU, SKU.id == InventoryLevel.sku_id)
            .filter(SKU.shade_id == shade.id)
        )
        if args.size:
            q = q.filter(SKU.size == args.size)
        inbound = _inbound_map(db, shade.id)
        rows = []
        for level, w, sku in q.all():
            row = _level_row(level, w, sku, shade, regions)
            row["inbound_units"] = inbound.get((sku.id, w.id), 0)
            demand = row["est_daily_demand"]
            row["cover_incl_inbound"] = (round((level.current_stock + row["inbound_units"]) / demand, 1)
                                         if demand else row["days_of_cover"])
            rows.append(row)
        rows.sort(key=lambda r: r["cover_incl_inbound"])
        out.append({"shade": shade.shade_name, "family": shade.shade_family, "levels": rows})
    note = None
    if len(shades) > 1:
        note = "Several shades matched; ask the user which one if it matters: " + ", ".join(s.shade_name for s in shades)
    return {"matches": out, "note": note}


def demand_trend(db: Session, args: DemandTrendInput) -> dict:
    """Units sold in the last N days vs the N days before, by region (from sales_history)."""
    today = get_simulation_date()
    start_recent = today - timedelta(days=args.days)
    start_prev = start_recent - timedelta(days=args.days)
    region = _resolve_region(db, args.region)
    shade_ids = [s.id for s in _resolve_shades(db, args.shade)] if args.shade else None

    def totals(start, end) -> dict[int, int]:
        q = db.query(SalesHistory.region_id, func.sum(SalesHistory.quantity_sold)).filter(
            SalesHistory.date > start, SalesHistory.date <= end
        )
        if shade_ids:
            q = q.join(SKU, SKU.id == SalesHistory.sku_id).filter(SKU.shade_id.in_(shade_ids))
        if region:
            q = q.filter(SalesHistory.region_id == region.id)
        return {rid: int(qty or 0) for rid, qty in q.group_by(SalesHistory.region_id).all()}

    recent, prev = totals(start_recent, today), totals(start_prev, start_recent)
    names = _regions(db)
    rows = []
    for rid in sorted(set(recent) | set(prev)):
        r, p = recent.get(rid, 0), prev.get(rid, 0)
        rows.append({
            "region": names.get(rid, str(rid)),
            "units_last_period": r,
            "units_previous_period": p,
            "change_pct": round((r - p) / p * 100, 1) if p else None,
        })
    rows.sort(key=lambda x: -(x["units_last_period"]))
    r_all, p_all = sum(recent.values()), sum(prev.values())
    return {
        "shade": args.shade or "all shades",
        "period_days": args.days,
        "period_end": today.isoformat(),
        "by_region": rows,
        "total_last_period": r_all,
        "total_previous_period": p_all,
        "total_change_pct": round((r_all - p_all) / p_all * 100, 1) if p_all else None,
    }


def _sku_by_code(db: Session, code: str) -> tuple[SKU, Shade]:
    sku = db.query(SKU).filter(func.lower(SKU.sku_code) == code.strip().lower()).first()
    if not sku:
        raise ToolError(f"Unknown SKU code '{code}'. Get SKU codes from shade_stock or find_stock_risks.")
    return sku, db.query(Shade).filter(Shade.id == sku.shade_id).first()


def _level(db: Session, wh: Warehouse, sku: SKU) -> InventoryLevel:
    level = db.query(InventoryLevel).filter(
        InventoryLevel.warehouse_id == wh.id, InventoryLevel.sku_id == sku.id
    ).first()
    if not level:
        raise ToolError(f"{wh.city} has no inventory record for {sku.sku_code}.")
    return level


def _inbound(db: Session, sku: SKU, dest: Warehouse) -> int:
    """Units of this SKU already headed to dest in pending, approved or in-transit transfers."""
    return int(db.query(func.coalesce(func.sum(InventoryTransfer.quantity), 0)).filter(
        InventoryTransfer.sku_id == sku.id,
        InventoryTransfer.to_warehouse_id == dest.id,
        InventoryTransfer.status.in_(["PENDING", "APPROVED", "IN_TRANSIT"]),
    ).scalar())


def transfer_sources(db: Session, args: TransferSourcesInput) -> dict:
    """Warehouses holding stock of this SKU above their reorder point, best source first."""
    sku, shade = _sku_by_code(db, args.sku_code)
    dest = _resolve_warehouse(db, args.to_warehouse)
    dest_level = _level(db, dest, sku)
    demand = _daily_demand(dest_level)
    inbound = _inbound(db, sku, dest)
    need = None
    if demand:
        need = max(0, round(TARGET_DAYS * demand - dest_level.current_stock - inbound))

    regions = _regions(db)
    rows = []
    for level, wh in (
        db.query(InventoryLevel, Warehouse)
        .join(Warehouse, Warehouse.id == InventoryLevel.warehouse_id)
        .filter(InventoryLevel.sku_id == sku.id, Warehouse.id != dest.id)
        .all()
    ):
        spare = level.current_stock - level.reorder_point
        if spare <= 0:
            continue
        rows.append({
            "warehouse": wh.city,
            "warehouse_code": wh.code,
            "same_region_as_destination": wh.region_id == dest.region_id,
            "region": regions.get(wh.region_id, ""),
            "stock_units": level.current_stock,
            "spare_above_reorder_point": spare,
            "days_of_cover": round(level.days_of_cover, 1),
        })
    # Best first: sources that can cover the whole need, then same region (shorter haul), then most spare.
    def rank(r):
        covers = need is not None and r["spare_above_reorder_point"] >= need
        return (not covers, not r["same_region_as_destination"], -r["spare_above_reorder_point"])
    rows.sort(key=rank)
    for r in rows:
        r["can_cover_full_need"] = need is not None and r["spare_above_reorder_point"] >= need
    return {
        "sku_code": sku.sku_code,
        "shade": shade.shade_name,
        "size": sku.size,
        "destination": {
            "warehouse": dest.city,
            "stock_units": dest_level.current_stock,
            "days_of_cover": round(dest_level.days_of_cover, 1),
            "already_inbound_units": inbound,
            "units_needed_for_target_cover": need,
            "target_days_of_cover": TARGET_DAYS,
        },
        "sources": rows[:6],
    }


def propose_transfer(db: Session, args: ProposeTransferInput) -> dict:
    """Validate a transfer and project cover on both sides. Writes nothing."""
    sku, shade = _sku_by_code(db, args.sku_code)
    src = _resolve_warehouse(db, args.from_warehouse)
    dst = _resolve_warehouse(db, args.to_warehouse)
    if src.id == dst.id:
        raise ToolError("Source and destination are the same warehouse.")
    src_level, dst_level = _level(db, src, sku), _level(db, dst, sku)
    spare = src_level.current_stock - src_level.reorder_point
    if spare <= 0:
        raise ToolError(f"{src.city} has {src_level.current_stock} units, at or below its reorder point "
                        f"({src_level.reorder_point}); it cannot spare stock.")
    if args.quantity > spare:
        raise ToolError(f"{src.city} can spare at most {spare} units of {sku.sku_code} "
                        f"(stock {src_level.current_stock}, reorder point {src_level.reorder_point}).")

    def cover(level: InventoryLevel, new_stock: int) -> float | None:
        demand = _daily_demand(level)
        return round(new_stock / demand, 1) if demand else None

    inbound = _inbound(db, sku, dst)
    dst_after = dst_level.current_stock + args.quantity

    return {
        "accepted": True,
        "note": "Validated only. Nothing was created; the admin creates it from the card.",
        "sku_id": sku.id,
        "sku_code": sku.sku_code,
        "shade": shade.shade_name,
        "size": sku.size,
        "quantity": args.quantity,
        "reason": args.reason,
        "from": {"id": src.id, "city": src.city, "code": src.code,
                 "stock_before": src_level.current_stock, "stock_after": src_level.current_stock - args.quantity,
                 "cover_before": round(src_level.days_of_cover, 1),
                 "cover_after": cover(src_level, src_level.current_stock - args.quantity)},
        "to": {"id": dst.id, "city": dst.city, "code": dst.code,
               "stock_before": dst_level.current_stock, "stock_after": dst_after,
               "cover_before": round(dst_level.days_of_cover, 1),
               "cover_after": cover(dst_level, dst_after),
               "already_inbound_units": inbound,
               "cover_after_incl_inbound": cover(dst_level, dst_after + inbound)},
    }


def open_transfers(db: Session, _: NoInput) -> dict:
    rows = [{
        "id": t["id"],
        "status": t["status"],
        "sku_code": t["sku_code"],
        "shade": t["shade_name"],
        "quantity": t["quantity"],
        "from": (t["from_warehouse"] or {}).get("city"),
        "to": (t["to_warehouse"] or {}).get("city"),
        "reason": t["reason"],
    } for t in get_recommended_transfers(db)]
    return {"count": len(rows), "transfers": rows[:20]}


def dealer_performance(db: Session, args: DealerInput) -> dict:
    region = _resolve_region(db, args.region)
    rows = get_dealer_performance(db, region.id if region else None)
    keep = ("name", "code", "city", "tier", "performance_score", "total_orders", "ai_adoption_rate")
    slim = [{k: d[k] for k in keep} for d in rows]
    return {
        "region": region.name if region else "all",
        "dealer_count": len(slim),
        "top": slim[: args.limit],
        "bottom": slim[-args.limit:][::-1] if len(slim) > args.limit else [],
        "note": "performance_score is 0-100 from the dealer record",
    }


def list_shades(db: Session, args: ListShadesInput) -> dict:
    q = db.query(Shade)
    if args.family:
        q = q.filter(func.lower(Shade.shade_family) == args.family.strip().lower())
    shades = q.order_by(Shade.shade_name).all()
    return {
        "count": len(shades),
        "families": sorted({s.shade_family for s in db.query(Shade).all()}),
        "shades": [{"name": s.shade_name, "family": s.shade_family, "trending": bool(s.is_trending)} for s in shades],
        "regions": sorted(_regions(db).values()),
        "warehouses": [f"{w.city} ({w.code})" for w in db.query(Warehouse).order_by(Warehouse.city).all()],
    }


# ───────────────────────────── registry ─────────────────────────────

_OPT_STR = {"type": "string"}

TOOLS: dict[str, tuple[Callable[[Session, Any], dict], type[BaseModel], dict]] = {
    "network_overview": (network_overview, NoInput, {
        "description": "Health of every warehouse: critical, low and overstocked SKU counts, capacity used and "
                       "revenue at risk. Start here for broad questions about the network.",
        "input_schema": {"type": "object", "properties": {}},
    }),
    "find_stock_risks": (find_stock_risks, StockRisksInput, {
        "description": "List inventory items at stockout risk (under 7 days of cover, most urgent first) or "
                       "overstocked (over 90 days of cover, worst first). Filter by region, warehouse or shade.",
        "input_schema": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["stockout", "overstock"]},
            "region": {**_OPT_STR, "description": "North, South, East, West or Central"},
            "warehouse": {**_OPT_STR, "description": "City name or warehouse code, e.g. Pune or WH-PUN-01"},
            "shade": {**_OPT_STR, "description": "Shade name, e.g. Bridal Red"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 25},
        }, "required": ["kind"]},
    }),
    "shade_stock": (shade_stock, ShadeStockInput, {
        "description": "Stock, reorder point, days of cover, estimated daily demand and units already inbound "
                       "in open transfers for one shade in every warehouse, per pack size (lowest cover first). "
                       "Returns the SKU codes needed by the transfer tools.",
        "input_schema": {"type": "object", "properties": {
            "shade": {"type": "string"},
            "size": {"type": "string", "enum": ["1L", "4L", "10L", "20L"]},
        }, "required": ["shade"]},
    }),
    "demand_trend": (demand_trend, DemandTrendInput, {
        "description": "Units sold in the last N days vs the N days before, by region, from sales history. "
                       "Optionally for one shade or one region.",
        "input_schema": {"type": "object", "properties": {
            "shade": _OPT_STR,
            "region": _OPT_STR,
            "days": {"type": "integer", "minimum": 7, "maximum": 90},
        }},
    }),
    "transfer_sources": (transfer_sources, TransferSourcesInput, {
        "description": "For one SKU and a destination warehouse: units already inbound in open transfers, "
                       "how many more the destination needs for 30 days of cover, and which other warehouses have spare stock above their reorder point.",
        "input_schema": {"type": "object", "properties": {
            "sku_code": {"type": "string"},
            "to_warehouse": {"type": "string"},
        }, "required": ["sku_code", "to_warehouse"]},
    }),
    "propose_transfer": (propose_transfer, ProposeTransferInput, {
        "description": "Validate a stock transfer and project days of cover on both sides after it (also counting "
                       "units already inbound in open transfers). Rejects "
                       "transfers the source cannot spare. Creates nothing: the user creates it from the card "
                       "shown with your answer. Call this before recommending any transfer.",
        "input_schema": {"type": "object", "properties": {
            "sku_code": {"type": "string"},
            "from_warehouse": {"type": "string"},
            "to_warehouse": {"type": "string"},
            "quantity": {"type": "integer", "minimum": 1},
            "reason": {"type": "string", "description": "One short sentence for the transfer record"},
        }, "required": ["sku_code", "from_warehouse", "to_warehouse", "quantity"]},
    }),
    "open_transfers": (open_transfers, NoInput, {
        "description": "Transfers that are pending, approved or in transit.",
        "input_schema": {"type": "object", "properties": {}},
    }),
    "dealer_performance": (dealer_performance, DealerInput, {
        "description": "Top and bottom dealers by performance score, optionally in one region.",
        "input_schema": {"type": "object", "properties": {
            "region": _OPT_STR,
            "limit": {"type": "integer", "minimum": 1, "maximum": 15},
        }},
    }),
    "list_shades": (list_shades, ListShadesInput, {
        "description": "Valid shade names (optionally one family), shade families, regions and warehouses. "
                       "Use when a name the user gave is not recognised.",
        "input_schema": {"type": "object", "properties": {"family": _OPT_STR}},
    }),
}

TOOL_DEFINITIONS = [{"name": name, **spec} for name, (_, _, spec) in TOOLS.items()]


def run_tool(db: Session, name: str, raw_input: dict) -> dict:
    """Validate input and run a tool. Raises ToolError for anything the model should correct."""
    if name not in TOOLS:
        raise ToolError(f"Unknown tool '{name}'.")
    fn, model, _ = TOOLS[name]
    try:
        args = model.model_validate(raw_input or {})
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'input'}: {err['msg']}" for err in e.errors())
        raise ToolError(f"Invalid input for {name}: {problems}") from None
    return fn(db, args)
