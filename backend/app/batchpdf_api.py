# -*- coding: utf-8 -*-
"""批量 PDF 报告：多条记录 → 目录页 + 合并 PDF。

复用现有单条 PDF 生成（recexport.build_pdf，与 export_api 同一条路径），
目录页与合并逻辑全在 23 本文件，不写进 22。

扩展点：
  BATCHPDF_HOOKS: list[Callable[[str, dict], None]]
    on_build —— 合并完成后触发，payload = {path, kind, ids, count}
    后续功能（自动归档、加签名水印、上传等）注册函数即可挂接。
"""
from __future__ import annotations

import io
import os
import shutil
import tempfile
from datetime import datetime
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .api import get_conn
from .export_api import enforce_export_quota, exports_dir
from .service import open_store, src_import

router = APIRouter(prefix="/api/batchpdf")

Hook = Callable[[str, dict], None]
BATCHPDF_HOOKS: list[Hook] = []


def notify(event: str, payload: dict) -> None:
    for fn in list(BATCHPDF_HOOKS):
        try:
            fn(event, payload)
        except Exception:                          # noqa: BLE001
            pass


class BatchIn(BaseModel):
    kind: str = "reaction"          # sample / reaction
    collection_id: int | None = None
    ids: list[int] | None = Field(default=None, max_length=50)  # 指定 ID（优先于集合）
    title: str = "实验记录汇编"


def _targets(kind: str, collection_id: int | None, ids: list[int] | None,
             conn) -> list[dict]:
    table = "samples" if kind == "sample" else "reactions"
    # samples 用 name，reactions 用 title —— 统一别名成 title
    col = "name" if kind == "sample" else "title"
    if ids is not None:
        ids = list(dict.fromkeys(ids))
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id, {col} AS title, code FROM {table} WHERE id IN ({marks})",
            ids).fetchall()
        order = {v: i for i, v in enumerate(ids)}
        return sorted((dict(r) for r in rows), key=lambda r: order.get(r["id"], 999))
    if collection_id is None:
        rows = conn.execute(f"SELECT id, {col} AS title, code FROM {table} ORDER BY id").fetchall()
    else:
        rows = conn.execute(
            f"SELECT id, {col} AS title, code FROM {table} WHERE collection_id=? ORDER BY id",
            (collection_id,)).fetchall()
    return [dict(r) for r in rows]


def _cover(entries: list[dict], title: str) -> bytes:
    """用 reportlab 画目录页（中文用系统字体，纯本地）。"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    fonts = [
        ("C:/Windows/Fonts/msyh.ttc", "CN"),
        ("C:/Windows/Fonts/simsun.ttc", "CN"),
        ("C:/Windows/Fonts/simhei.ttf", "CN"),
    ]
    font = "Helvetica"
    for path, name in fonts:
        if os.path.isfile(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                font = name
                break
            except Exception:                      # noqa: BLE001
                continue

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setFont(font, 20)
    c.drawString(60, h - 80, title)
    c.setFont(font, 10)
    c.drawString(60, h - 100, f"生成时间 {datetime.now().astimezone().isoformat(timespec='minutes')} · 共 {len(entries)} 条")
    y = h - 140
    c.setFont(font, 11)
    for i, e in enumerate(entries, 1):
        if y < 60:
            c.showPage(); c.setFont(font, 11); y = h - 60
        label = f"{i:02d}. {e.get('code') or ''} {e.get('title') or e['id']}".strip()
        c.drawString(60, y, label[:70])
        y -= 22
    c.showPage()
    c.save()
    return buf.getvalue()


@router.post("")
def build_batch(p: BatchIn, conn=Depends(get_conn)):
    if p.kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    # ids 与 collection_id 都未提供表示「全部」，由 _targets() 按全库查询。
    # 指定库时校验库类型与 kind 一致（两类库 id 空间重叠，防跨类错取）。
    if p.collection_id is not None:
        crow = conn.execute("SELECT kind FROM collections WHERE id=?",
                            (p.collection_id,)).fetchone()
        if crow is None or crow["kind"] != p.kind:
            raise HTTPException(400, "所选库不存在或与记录类型不匹配")
    entries = _targets(p.kind, p.collection_id, p.ids, conn)
    if not entries:
        raise HTTPException(400, "没有符合条件的记录")
    if len(entries) > 50:
        raise HTTPException(400, "一次最多 50 条（PDF 生成较慢）")

    tmpdir = tempfile.mkdtemp(prefix="eln2-batchpdf-")
    try:
        rx = src_import("recexport")
        parts: list[str] = []
        ok_entries: list[dict] = []
        with open_store(write=False) as (st, _):
            for i, e in enumerate(entries, 1):
                page = rx.gather(st, p.kind, e["id"], att_paths=True)
                if page is None:
                    continue
                path = os.path.join(tmpdir, f"{i:03d}.pdf")
                rx.build_pdf(page, path)
                parts.append(path)
                ok_entries.append(e)
        if not parts:
            raise HTTPException(400, "没有可导出的记录")

        from pypdf import PdfWriter, PdfReader
        writer = PdfWriter()
        cover = _cover(ok_entries, p.title)
        with open(os.path.join(tmpdir, "_cover.pdf"), "wb") as f:
            f.write(cover)
        for path in [os.path.join(tmpdir, "_cover.pdf")] + parts:
            reader = PdfReader(path)
            for pg in reader.pages:
                writer.add_page(pg)
        # 写到 exports/ 永久保存（与单条导出一致，桌面壳下载更稳）
        # 2026-12-19：文件名加时间戳 + 限长，避免同名 title 互相覆盖 / 超长路径
        safe = "".join(ch for ch in p.title if ch not in '\\/:*?"<>|') or "batch"
        safe = safe[:80].strip().rstrip(".")
        safe = safe or "batch"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = exports_dir()
        out = out_dir / f"{safe}-{stamp}.pdf"
        with open(out, "wb") as f:
            writer.write(f)

        enforce_export_quota(out)
        notify("on_build", {"path": str(out), "kind": p.kind,
                            "ids": [e["id"] for e in ok_entries], "count": len(ok_entries)})
        return {"ok": True, "filename": out.name, "path": str(out),
                "size": out.stat().st_size, "count": len(ok_entries)}
    except HTTPException:
        raise
    except Exception as exc:                       # noqa: BLE001
        raise HTTPException(500, f"批量导出失败：{exc}")
    finally:
        # 成功、失败、HTTPException 都要清掉打包用的临时 PDF 目录；
        # 之前成功路径直接 return，未删除 tmpdir（每次批量导出都漏一份）。
        shutil.rmtree(tmpdir, ignore_errors=True)
