# -*- coding: utf-8 -*-
"""条码/二维码 API：GET /api/barcode/{kind}/{oid}（SVG），GET /api/barcode/solve。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from . import api as api_mod
from .api import get_conn
from .service import src_import

router = APIRouter(prefix="/api/barcode")


@router.get("/solve")
def solve(code: str = Query(""), default_kind: str = Query("sample"),
          conn=Depends(get_conn)) -> dict:
    bc = src_import("barcode")
    got = bc.parse_code(code, default_kind)
    if not got.get("ok"):
        raise HTTPException(400, got.get("message", "无法识别"))
    table = "reactions" if got["kind"] == "reaction" else "samples"
    row = conn.execute(f"SELECT id FROM {table} WHERE id=?", (got["id"],)).fetchone()
    if row is None:
        raise HTTPException(404, f"没有找到{got['label']}")
    return got


@router.get("/structure/{kind}/{oid}.svg")
def barcode_structure(kind: str, oid: int, request: Request, conn=Depends(get_conn)):
    """标签码弹窗用的 2D 结构式 / 反应式缩略图。"""
    if kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    if kind == "sample":
        return api_mod.structure_sample(oid, request, w=260, h=170, conn=conn)
    drawings = api_mod._drawings(conn, "reaction", oid)
    svg = next((d.get("svg") for d in drawings if d.get("svg")), None)
    if svg:
        return api_mod._svg_response(request, svg, f"barcode-rxn-{oid}-{svg[:80]}")
    smi = next((d.get("smiles") for d in drawings if d.get("smiles")), None)
    if smi:
        parts = [p for p in smi.split(">") if p and p != "*"]
        chemview = api_mod.chemview
        return api_mod._svg_response(
            request, chemview.svg_from_smiles(parts[0], 260, 170),
            f"barcode-smiles-{parts[0]}")
    raise HTTPException(404, "该反应暂无结构图")


@router.get("/text/{kind}/{oid}")
def barcode_text(kind: str, oid: int, conn=Depends(get_conn)) -> dict:
    if kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    bc = src_import("barcode")
    try:
        text = bc.qr_text(conn, kind, oid)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    return {"kind": kind, "id": oid, "text": text,
            "short_code": bc.short_code(kind, oid)}


@router.get("/{kind}/{oid}")
def barcode_svg(kind: str, oid: int, size: float = Query(140, ge=60, le=1024),
                conn=Depends(get_conn)) -> Response:
    if kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    table = "samples" if kind == "sample" else "reactions"
    row = conn.execute(f"SELECT id FROM {table} WHERE id=?", (oid,)).fetchone()
    if row is None:
        raise HTTPException(404, "记录不存在")
    bc = src_import("barcode")
    try:
        text = bc.qr_text(conn, kind, oid)
    except KeyError as exc:
        raise HTTPException(404, str(exc))
    svg = bc.qr_svg(kind, oid, size=size, text=text)
    return Response(content=svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=3600"})
