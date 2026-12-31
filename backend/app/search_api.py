# -*- coding: utf-8 -*-
"""结构检索 API：GET /api/search/structure。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .api import get_conn
from .service import src_import

router = APIRouter(prefix="/api/search")


@router.get("/structure")
def structure_search(q: str = Query("", max_length=20000),
                     mode: str = Query("substructure"),
                     threshold: float = Query(0.6, ge=0.0, le=1.0),
                     limit: int = Query(100, ge=1, le=500),
                     conn=Depends(get_conn)) -> dict:
    mod = src_import("structure_search")
    try:
        hits = mod.search(conn, q, mode=mode, threshold=threshold, limit=limit)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"mode": mode, "total": len(hits), "items": hits}
