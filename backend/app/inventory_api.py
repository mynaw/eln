# -*- coding: utf-8 -*-
"""库存 API：消耗扣减、预警、流水。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from . import audit
from .api import get_conn
from .service import guard_unlocked, open_store, src_import

router = APIRouter(prefix="/api/inventory")


class ConsumeIn(BaseModel):
    sample_id: int
    amount: float
    unit: str | None = None
    reaction_id: int | None = None
    note: str | None = None


@router.post("/consume")
def consume(p: ConsumeIn) -> dict:
    inv = src_import("inventory")
    with open_store() as (st, _):
        # 消耗会直接 UPDATE samples.amount：定稿/签名记录的只读保护必须同样覆盖这里
        guard_unlocked(st, "sample", p.sample_id)
        r = inv.consume(st, p.sample_id, p.amount, p.unit,
                        reaction_id=p.reaction_id, note=p.note)
        if not r.get("ok"):
            raise HTTPException(400, r.get("reason", "消耗登记失败"))
        audit.append(st.conn, "consume", "sample", p.sample_id,
                     f"库存消耗 {p.amount}{p.unit or ''}"
                     + (f"（扣减 {r['deducted']}，余 {r['remaining']}）"
                        if r["deducted"] is not None else "（仅流水）"),
                     after={"amount": p.amount, "unit": p.unit,
                            "deducted": r["deducted"], "remaining": r["remaining"]})
    return r


@router.get("/alerts")
def alerts(days: int = Query(30, ge=1, le=365), conn=Depends(get_conn)) -> dict:
    return src_import("inventory").alerts(conn, days=days)


@router.get("/consumption")
def consumption(sample_id: int | None = None, limit: int = Query(100, ge=1, le=1000),
                conn=Depends(get_conn)) -> dict:
    sql = "SELECT * FROM stock_consumption"
    args: list = []
    if sample_id is not None:
        sql += " WHERE sample_id=?"; args.append(sample_id)
    sql += " ORDER BY id DESC LIMIT ?"; args.append(limit)
    return {"items": [dict(r) for r in conn.execute(sql, tuple(args)).fetchall()]}
