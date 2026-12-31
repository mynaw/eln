# -*- coding: utf-8 -*-
"""打印与标签：A4 记录打印页 + Brady 风格标签 PDF + 打印设置。

标签用 reportlab 画；结构式用 22_ELN 的 chem.render 出位图再贴进去，
中文用 UnicodeCIDFont('STSong-Light')，不依赖系统字体文件。
设置存在 meta 表（key=print_settings），桌面端与网页端共享。
"""
from __future__ import annotations

import html
import io
import json
import math
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

from .service import open_store, src_import

router = APIRouter(prefix="/api/print")
page_router = APIRouter()          # /print/... 不在 /api 下

FONT = "STSong-Light"
_pdfmetrics_ready = False

PRESETS: dict[str, tuple[float, float] | None] = {
    "brady-25x12": (25.4, 12.7),
    "brady-38x19": (38.1, 19.05),
    "brady-50x25": (50.0, 25.0),
    "a4-3x8": None,               # A4 整版，3 列 × 8 行（63.5 × 33.9 mm）
}
DEFAULT_SETTINGS = {
    "preset": "brady-38x19",
    "copies": 4,
    "fields": ["code", "cas", "formula", "mw", "date"],
    "include_structure": True,
    "a4_structure": True,
    "custom_w": 60.0,
    "custom_h": 30.0,
}
# 自定义尺寸的合法区间（mm）：太小的标签印不出字，太大的多半是输错了
SIZE_MIN_W, SIZE_MAX_W = 10.0, 210.0
SIZE_MIN_H, SIZE_MAX_H = 8.0, 297.0
MAX_BATCH_LABELS = 800          # 一次最多出 800 张，防止误点把服务打满
FIELD_LABELS = {
    "code": "编号",
    "cas": "CAS",
    "formula": "分子式",
    "mw": "分子量",
    "location": "存放",
    "purity": "纯度",
    "date": "日期",
    "qr": "二维码",
    "barcode": "Code128 条码",
}


def _ensure_font() -> None:
    global _pdfmetrics_ready
    if _pdfmetrics_ready:
        return
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    _pdfmetrics_ready = True


# ---------------------------------------------------------------- 设置

class SettingsIn(BaseModel):
    preset: str = "brady-38x19"
    copies: int = 4
    fields: list[str] = DEFAULT_SETTINGS["fields"]
    include_structure: bool = True
    a4_structure: bool = True
    custom_w: float = 60.0
    custom_h: float = 30.0


def _clamp_size(w: float, h: float) -> tuple[float, float]:
    """自定义尺寸夹到合法区间；返回 (w_mm, h_mm)。"""
    try:
        w = float(w)
        h = float(h)
    except (TypeError, ValueError):
        raise HTTPException(400, "自定义尺寸必须是数字")
    if not (SIZE_MIN_W <= w <= SIZE_MAX_W) or not (SIZE_MIN_H <= h <= SIZE_MAX_H):
        raise HTTPException(
            400,
            f"自定义尺寸需在 {SIZE_MIN_W:g}–{SIZE_MAX_W:g} × "
            f"{SIZE_MIN_H:g}–{SIZE_MAX_H:g} mm 之间",
        )
    return round(w, 1), round(h, 1)


def _load_settings(st) -> dict:
    raw = st.get_meta("print_settings")
    data = dict(DEFAULT_SETTINGS)
    if raw:
        try:
            data.update(json.loads(raw))
        except ValueError:
            pass
    if data.get("preset") not in PRESETS and data.get("preset") != "custom":
        data["preset"] = DEFAULT_SETTINGS["preset"]
    try:
        data["custom_w"], data["custom_h"] = _clamp_size(
            data.get("custom_w", 60.0), data.get("custom_h", 30.0)
        )
    except HTTPException:
        data["custom_w"], data["custom_h"] = 60.0, 30.0
    return data


def _resolve_size(preset: str, saved: dict,
                  w: float | None = None, h: float | None = None
                  ) -> tuple[float, float] | None:
    """preset → 单张尺寸 (mm)；A4 整版返回 None。"""
    if preset == "a4-3x8":
        return None
    if preset == "custom":
        return _clamp_size(
            w if w is not None else saved.get("custom_w", 60.0),
            h if h is not None else saved.get("custom_h", 30.0),
        )
    if preset not in PRESETS:
        raise HTTPException(400, "未知的标签尺寸")
    return PRESETS[preset]  # type: ignore[return-value]


@router.get("/settings")
def get_settings() -> dict:
    with open_store(write=False) as (st, _):
        return _load_settings(st)


@router.put("/settings")
def put_settings(p: SettingsIn) -> dict:
    if p.preset not in PRESETS and p.preset != "custom":
        raise HTTPException(400, "未知的标签尺寸")
    cw, ch = _clamp_size(p.custom_w, p.custom_h)
    data = {
        "preset": p.preset,
        "copies": max(1, min(200, p.copies)),
        "fields": [f for f in p.fields if f in FIELD_LABELS],
        "include_structure": p.include_structure,
        "a4_structure": p.a4_structure,
        "custom_w": cw,
        "custom_h": ch,
    }
    with open_store() as (st, _):
        st.set_meta("print_settings", json.dumps(data, ensure_ascii=False))
    return {"ok": True, **data}


# ---------------------------------------------------------------- 取记录

def _record(st, kind: str, oid: int) -> dict:
    table = "samples" if kind == "sample" else "reactions"
    row = st.one(f"SELECT * FROM {table} WHERE id=?", (oid,))
    if not row:
        raise HTTPException(404, "记录不存在")
    d = dict(row)
    d["_kind"], d["_oid"] = kind, oid
    return d


def _structure_image(chem, rec, w_px: int = 420, h_px: int = 260):
    mol = chem.mol_from_record(rec)
    if mol is None:
        return None
    img = chem.render(mol, w_px, h_px)
    if img is None:
        return None
    from PIL import Image, ImageChops

    canvas_img = Image.new("RGB", img.size, "white")
    if img.mode == "RGBA":
        canvas_img.paste(img, mask=img.split()[-1])
    else:
        canvas_img.paste(img.convert("RGB"))

    # 裁掉渲染图四周的白边，否则标签里的结构只占一小块
    bg = Image.new("RGB", canvas_img.size, "white")
    bbox = ImageChops.difference(canvas_img, bg).getbbox()
    if bbox:
        m = 4
        bbox = (
            max(0, bbox[0] - m),
            max(0, bbox[1] - m),
            min(canvas_img.width, bbox[2] + m),
            min(canvas_img.height, bbox[3] + m),
        )
        canvas_img = canvas_img.crop(bbox)

    buf = io.BytesIO()
    canvas_img.save(buf, format="PNG")
    buf.seek(0)
    return ImageReader(buf)


# ---------------------------------------------------------------- 标签 PDF

def _wrap(text: str, max_w: float, size: float) -> list[str]:
    """按宽度贪心换行：优先在空格/连字符处断，中文逐字断。"""
    if pdfmetrics.stringWidth(text, FONT, size) <= max_w:
        return [text]
    lines: list[str] = []
    cur = ""
    for ch in text:
        trial = cur + ch
        if not cur or pdfmetrics.stringWidth(trial, FONT, size) <= max_w:
            cur = trial
            continue
        cut = max(cur.rfind(" "), cur.rfind("-"), cur.rfind("/"))
        if cut >= len(cur) * 0.5:              # 断点靠后就在这儿断，别把词切太碎
            lines.append(cur[: cut + 1].rstrip())
            cur = cur[cut + 1 :] + ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def _name_lines(text: str, max_w: float, base_size: float) -> tuple[list[str], float]:
    """名称最多排两行：字号从 base 往下找，实在放不下就截断加省略号。"""
    size = base_size
    lines: list[str] = []
    while size >= 3.8:
        lines = _wrap(text, max_w, size)
        if len(lines) <= 2:
            break
        size -= 0.4
    if len(lines) > 2:
        lines = lines[:2]
        tail = lines[1]
        while tail and pdfmetrics.stringWidth(tail + "…", FONT, size) > max_w:
            tail = tail[:-1]
        lines[1] = tail + "…"
    return [_fit_line(t, max_w, size) for t in lines], size


def _draw_label(c: canvas.Canvas, x: float, y: float, w: float, h: float,
                rec: dict, img, fields: list[str], include_structure: bool) -> None:
    scale = max(1.0, min(1.9, h / (19.05 * mm)))
    pad = 1.3 * mm * min(scale, 1.5)
    c.saveState()
    c.translate(x, y)
    c.setStrokeColorRGB(0.85, 0.86, 0.88)
    c.setLineWidth(0.3)
    c.rect(0, 0, w, h)

    text_x = pad
    text_w = w - 2 * pad
    text_right = w - pad
    code_type = "qr" if "qr" in fields else ("barcode" if "barcode" in fields else None)
    if code_type and rec.get("_oid"):
        from .service import src_import
        bc = src_import("barcode")
        code_size = min(h - 2 * pad, 14 * mm * scale) if code_type == "qr" else                     min(h * 0.45, 34 * mm * scale)
        code_x = w - pad - (code_size if code_type == "qr" else code_size)
        bc.draw_on_pdf(c, rec.get("_kind", "sample"), rec["_oid"],
                       code_x, pad, code_type=code_type,
                       inchikey=rec.get("inchikey"), size=code_size,
                       text=bc.text_from_record(rec))
        text_right = code_x - 1.5 * mm
    if include_structure and img is not None:
        img_w = min(w * 0.36, 16 * mm * scale)
        img_h = h - 2 * pad
        try:
            c.drawImage(img, pad, pad, width=img_w, height=img_h,
                        preserveAspectRatio=True, anchor="w", mask="auto")
            text_x = pad + img_w + 1.2 * mm
        except Exception:                     # noqa: BLE001
            pass
    # 文本区域 = 结构图右侧到条码左侧之间（同时勾选结构图+二维码时不能互相覆盖）
    text_w = max(8 * mm, text_right - text_x)

    name = (rec.get("name") or rec.get("title") or "").strip() or "（未命名）"
    name_lines, name_size = _name_lines(
        name, text_w, (8.2 if h > 20 * mm else 7.0) * scale
    )
    name_gap = name_size * 1.22
    name_h = name_gap * (len(name_lines) - 1) + name_size

    lines: list[str] = []
    for key in fields:
        if key == "code" and rec.get("code"):
            lines.append(rec["code"])
        elif key == "cas" and rec.get("cas"):
            lines.append(f"CAS {rec['cas']}")
        elif key == "formula" and rec.get("formula"):
            lines.append(rec["formula"])
        elif key == "mw" and rec.get("mw"):
            lines.append(f"MW {float(rec['mw']):.2f}")
        elif key == "location" and rec.get("location"):
            lines.append(rec["location"])
        elif key == "purity" and rec.get("purity"):
            lines.append(rec["purity"])
        elif key == "date":
            lines.append(str(rec.get("created") or "")[:10])
    size = (5.6 if h > 20 * mm else 5.0) * scale
    line_gap = size + 0.9 * mm * scale
    block_h = name_h + 0.9 * mm + line_gap * max(1, len(lines))
    top = h - pad
    if block_h < h - 2 * pad:              # 内容少时整体垂直居中，避免全挤在顶部
        top = h - (h - block_h) / 2

    c.setFillColorRGB(0.09, 0.11, 0.13)
    c.setFont(FONT, name_size)
    baseline = top - name_size
    for text in name_lines:
        c.drawString(text_x, baseline, text)
        baseline -= name_gap

    y = top - name_h - size - 0.8 * mm
    c.setFillColorRGB(0.28, 0.30, 0.34)
    c.setFont(FONT, size)
    for line in lines:
        if y < pad:
            break
        c.drawString(text_x, y, _fit_line(line, text_w, size))
        y -= size + 0.9 * mm * scale
    c.restoreState()


def _fit_line(text: str, max_w: float, size: float) -> str:
    if pdfmetrics.stringWidth(text, FONT, size) <= max_w:
        return text
    while text and pdfmetrics.stringWidth(text + "…", FONT, size) > max_w:
        text = text[:-1]
    return text + "…"


A4_COLS, A4_ROWS = 3, 8


def _field_list(fields: str | None, saved: dict) -> list[str]:
    raw = fields.split(",") if fields else saved["fields"]
    return [f for f in raw if f in FIELD_LABELS]


def _label_stream(st, chem, pairs: list[tuple[str, int]], copies: int,
                  include_structure: bool) -> list[tuple[dict, object]]:
    """(kind,id) → 「记录 × 份数」的平铺序列；每张记录的结构图只渲染一次。"""
    out: list[tuple[dict, object]] = []
    for kind, oid in pairs:
        rec = _record(st, kind, oid)
        img = _structure_image(chem, rec) if include_structure else None
        out.extend([(rec, img)] * copies)
    return out


def _render_labels(stream: list[tuple[dict, object]], size: tuple[float, float] | None,
                   field_list: list[str], include_structure: bool) -> tuple[bytes, int]:
    """按尺寸出 PDF；size=None 表示 A4 整版 3×8。返回 (pdf, 页数)。"""
    buf = io.BytesIO()
    if size is None:
        cell_w, cell_h = 63.5 * mm, 33.9 * mm
        margin_x = (210 * mm - A4_COLS * cell_w) / 2
        margin_y = (297 * mm - A4_ROWS * cell_h) / 2
        c = canvas.Canvas(buf, pagesize=(210 * mm, 297 * mm))
        pages, i = 0, 0
        while i < len(stream):
            for r in range(A4_ROWS):
                for col in range(A4_COLS):
                    if i >= len(stream):
                        break
                    rec, img = stream[i]
                    x = margin_x + col * cell_w
                    y = 297 * mm - margin_y - (r + 1) * cell_h
                    _draw_label(c, x, y, cell_w, cell_h, rec, img, field_list, include_structure)
                    i += 1
                if i >= len(stream):
                    break
            c.showPage()
            pages += 1
        c.save()
        return buf.getvalue(), pages

    w_mm, h_mm = size
    c = canvas.Canvas(buf, pagesize=(w_mm * mm, h_mm * mm))
    for rec, img in stream:
        _draw_label(c, 0, 0, w_mm * mm, h_mm * mm, rec, img, field_list, include_structure)
        c.showPage()
    c.save()
    return buf.getvalue(), max(1, len(stream))


def _pdf_response(pdf: bytes, name: str, labels: int, pages: int) -> Response:
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{_quote(name)}",
            "Cache-Control": "no-store",
            "X-Label-Count": str(labels),
            "X-Label-Pages": str(pages),
        },
    )


def _parse_items(st, items: str | None, collection: str | None,
                 tab: str) -> list[tuple[str, int]]:
    """支持 `items=sample:4,reaction:1` 或按集合取整批；默认 kind 由 tab 决定。"""
    default_kind = "reaction" if (tab or "").startswith("reaction") else "sample"
    if items and items.strip():
        out: list[tuple[str, int]] = []
        seen: set[tuple[str, int]] = set()
        for tok in items.split(","):
            tok = tok.strip()
            if not tok:
                continue
            head, _, tail = tok.partition(":")
            kind = head if head in ("sample", "reaction") else default_kind
            sid = tail or head
            try:
                oid = int(sid)
            except ValueError:
                continue
            if (kind, oid) in seen:           # 去重：重复勾选不重复出标签
                continue
            seen.add((kind, oid))
            out.append((kind, oid))
        return out

    if not collection:                      # 没给集合就不许「默认打全库」
        return []
    # 校验 collection：非数字 / 不存在的集合明确 400（以前 int() 失败被吞掉，
    # 反应标签会退化成打印整库，属于越权批量输出）。
    if collection not in ("all", "orphan"):
        try:
            cid = int(collection)
        except ValueError:
            raise HTTPException(400, "collection 参数不合法：应为 all / orphan / 数字集合 id")
        if st.one("SELECT id FROM collections WHERE id=?", (cid,)) is None:
            raise HTTPException(400, "集合不存在")
    table = "samples" if default_kind == "sample" else "reactions"
    sql = f"SELECT id FROM {table} WHERE 1=1"
    args: tuple = ()
    if collection == "orphan":
        sql += " AND collection_id IS NULL"
    elif collection != "all":
        cid = int(collection)
        crow = st.one("SELECT kind FROM collections WHERE id=?", (cid,))
        if crow is None or crow["kind"] != default_kind:
            raise HTTPException(400, "所选库不存在或与记录类型不匹配")
        sql += " AND collection_id=?"
        args = (cid,)
    sql += " ORDER BY id"
    return [(default_kind, r["id"]) for r in st.q(sql, args)]


@router.get("/label/{kind}/{oid}.pdf")
def label_pdf(kind: str, oid: int, preset: str | None = None,
              copies: int | None = None, fields: str | None = None,
              structure: int | None = None,
              w: float | None = None, h: float | None = None):
    if kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    _ensure_font()

    with open_store(write=False) as (st, chem):
        saved = _load_settings(st)          # 注意：不能再调 open_store（写锁不可重入）
        preset = preset or saved["preset"]
        size = _resolve_size(preset, saved, w, h)
        copies = max(1, min(200, copies or saved["copies"]))
        field_list = _field_list(fields, saved)
        include_structure = saved["include_structure"] if structure is None else bool(structure)
        stream = _label_stream(st, chem, [(kind, oid)], copies, include_structure)
        pdf, pages = _render_labels(stream, size, field_list, include_structure)

    rec = stream[0][0]
    name = rec.get("name") or rec.get("title") or f"{kind}-{oid}"
    return _pdf_response(pdf, f"{name}-label.pdf", copies, pages)


@router.get("/labels.pdf")
def labels_pdf(items: str | None = None, collection: str | None = None,
               tab: str = "samples", preset: str | None = None,
               copies: int | None = None, fields: str | None = None,
               structure: int | None = None,
               w: float | None = None, h: float | None = None):
    """批量标签：items 指定若干记录，或按 collection 打整批。"""
    _ensure_font()

    with open_store(write=False) as (st, chem):
        saved = _load_settings(st)
        preset = preset or saved["preset"]
        size = _resolve_size(preset, saved, w, h)
        per = max(1, min(200, copies or saved["copies"]))
        field_list = _field_list(fields, saved)
        include_structure = saved["include_structure"] if structure is None else bool(structure)

        pairs = _parse_items(st, items, collection, tab)
        if not pairs:
            raise HTTPException(400, "没有可打印的记录")
        total = len(pairs) * per
        if total > MAX_BATCH_LABELS:
            raise HTTPException(
                400,
                f"一次最多打印 {MAX_BATCH_LABELS} 张标签，当前 {len(pairs)} 条 × {per} 份"
                f" = {total} 张；请减少记录或份数",
            )
        stream = _label_stream(st, chem, pairs, per, include_structure)
        pdf, pages = _render_labels(stream, size, field_list, include_structure)

    stamp = f"{datetime.now():%Y%m%d-%H%M}"
    return _pdf_response(pdf, f"labels-{stamp}.pdf", total, pages)


@router.get("/labels/plan")
def labels_plan(count: int, copies: int = 1, preset: str | None = None,
                w: float | None = None, h: float | None = None) -> dict:
    """出图前的预估：几张标签、几页、是否超上限（前端用来提示）。"""
    with open_store(write=False) as (st, _):
        saved = _load_settings(st)
    preset = preset or saved["preset"]
    size = _resolve_size(preset, saved, w, h)
    per_page = A4_COLS * A4_ROWS if size is None else 1
    per = max(1, min(200, copies or saved["copies"]))
    total = max(0, count) * per
    return {
        "preset": preset,
        "per_page": per_page,
        "labels": total,
        "pages": math.ceil(total / per_page) if total else 0,
        "size": None if size is None else {"w": size[0], "h": size[1]},
        "over_limit": total > MAX_BATCH_LABELS,
        "limit": MAX_BATCH_LABELS,
    }


def _quote(s: str) -> str:
    from urllib.parse import quote

    return quote(s)


# ---------------------------------------------------------------- A4 打印页

def _fmt_block_time(value) -> str:
    """笔记块创建时间 → 'YYYY-MM-DD HH:MM'（兼容旧的无偏移字符串）。"""
    s = str(value or "").strip()
    if not s:
        return ""
    try:
        return datetime.fromisoformat(s.replace(" ", "T", 1)).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return s


@page_router.get("/print/{kind}/{oid}", response_class=HTMLResponse)
def print_page(kind: str, oid: int, auto: int = 0):
    if kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    with open_store(write=False) as (st, chem):
        rec = _record(st, kind, oid)
        svg = ""
        if rec.get("molfile") or rec.get("smiles"):
            mol = chem.mol_from_record(rec)
            if mol is not None:
                svg = chem.render_svg(mol, 520, 340) or ""
        comps = []
        if kind == "reaction":
            comps = [dict(r) for r in st.components(oid)]
        blocks = [dict(b) for b in st.blocks(kind, oid)]
        coll = st.one("SELECT name FROM collections WHERE id=?", (rec.get("collection_id"),))
        rec["collection_path"] = coll["name"] if coll else ""

    anomer_text = ""
    if kind == "sample":
        try:
            anomer_text = src_import("anomer").describe(rec)
        except Exception:                           # noqa: BLE001 —— 判定失败不影响打印
            anomer_text = ""
    title = (rec.get("name") or rec.get("title") or "").strip() or f"{kind}-{oid}"
    try:
        tags_text = src_import("store_tags").tag_text(rec.get("tags"))
    except Exception:                               # noqa: BLE001 —— 标签解析失败不影响打印
        tags_text = ""
    rows = []
    pairs = [
        ("编号", rec.get("code")),
        ("标签", tags_text),
        ("CAS", rec.get("cas")),
        ("分子式", rec.get("formula")),
        ("分子量", f"{float(rec['mw']):.2f}" if rec.get("mw") else ""),
        ("端基构型", anomer_text),
        ("纯度", rec.get("purity")),
        ("状态", rec.get("state")),
        ("存放", rec.get("location")),
        ("产率", f"{rec.get('yield_pct')} %" if rec.get("yield_pct") is not None else ""),
        ("条件", rec.get("conditions")),
        ("创建", rec.get("created")),
    ]
    for label, value in pairs:
        if value:
            rows.append(f"<tr><th>{html.escape(str(label))}</th><td>{html.escape(str(value))}</td></tr>")

    comp_html = ""
    if comps:
        try:
            stoich_mod = src_import("stoich")
            roles_mod = src_import("reaction_roles")
        except Exception:                          # noqa: BLE001
            stoich_mod = None
            roles_mod = None
        rows_html = []
        for c in comps:
            mm = None
            if stoich_mod is not None:
                try:
                    mm = stoich_mod.row_mmol(c)
                except Exception:                  # noqa: BLE001
                    mm = None
            amt = ("" if c.get("amount") is None
                   else f"{c['amount']} {c.get('unit') or ''}".strip())
            try:
                mw = (stoich_mod.effective_mw(c) if stoich_mod is not None
                      else (c.get("mw") if c.get("mw") is not None else c.get("s_mw")))
            except Exception:                      # noqa: BLE001
                mw = c.get("mw") if c.get("mw") is not None else c.get("s_mw")
            mw_text = "" if mw is None else f"{float(mw):g}"
            rows_html.append(
                f"<tr><td>{html.escape(str(c.get('role') or ''))}</td>"
                f"<td>{html.escape(roles_mod.comp_name(c) if roles_mod else str(c.get('s_name') or c.get('label') or ''))}</td>"
                f"<td>{html.escape(mw_text)}</td>"
                f"<td>{html.escape(amt)}</td>"
                f"<td>{'' if mm is None else f'{mm:.2f}'}</td>"
                f"<td>{'' if c.get('equivalents') is None else c['equivalents']}</td>"
                f"<td>{'' if c.get('actual') is None else c.get('actual')}</td></tr>"
            )
        body = "".join(rows_html)
        comp_html = (
            "<h2>反应组成</h2><table class='grid'><thead><tr>"
            "<th>角色</th><th>物质</th><th>摩尔质量</th><th>用量</th><th>摩尔量</th><th>当量</th><th>实测 g</th>"
            f"</tr></thead><tbody>{body}</tbody></table>"
        )

    proc = rec.get("procedure") or ""
    proc_html = f"<h2>操作</h2><p class='pre'>{html.escape(proc)}</p>" if proc else ""
    note = rec.get("note") or ""
    note_html = f"<h2>备注</h2><p class='pre'>{html.escape(note)}</p>" if note else ""

    block_html = ""
    if blocks:
        blocktext = src_import("blocktext")
        items = []
        n_step = 0
        for b in blocks:
            try:
                kind = b.get("kind") or "text"
                if kind == "step":
                    n_step += 1
                    v = blocktext.view(kind, b.get("content"), step_no=n_step)
                else:
                    v = blocktext.view(kind, b.get("content"))
            except Exception:                  # noqa: BLE001
                continue
            meta_bits: list[str] = []
            frag = ""
            if v["kind"] == "step":
                dur = v["duration"]
                if dur:
                    meta_bits.append(f"用时：{dur}")
                body = v["body"]
                frag = f"<p class='pre'><b>{html.escape(v['head'])}</b>"
                if body:
                    frag += f"<br>{html.escape(body)}"
                frag += "</p>"
            elif v["kind"] == "chem":
                t = v["text"]
                if t:
                    frag = f"<p class='pre'>结构：{html.escape(t)}</p>"
            elif v["kind"] == "table":
                cols = v["cols"]
                if cols:
                    rows_html = "".join(
                        "<tr>" + "".join(
                            f"<td>{html.escape(str(x))}</td>"
                            for x in r)
                        + "</tr>" for r in v["rows"])
                    head_html = "".join(f"<th>{html.escape(x)}</th>" for x in cols)
                    frag = (f"<table class='grid'><thead><tr>{head_html}</tr></thead>"
                            f"<tbody>{rows_html}</tbody></table>")
            elif v["kind"] == "calc":
                t = v["text"]
                if t:
                    frag = f"<p class='pre'>{html.escape(t)}</p>"
            else:
                t = v["text"]
                if t:
                    frag = f"<p class='pre'>{html.escape(t)}</p>"
            ts = _fmt_block_time(b.get("created"))
            if ts:
                meta_bits.append(f"创建 {ts}")
            if not frag:
                continue
            if meta_bits:
                frag += f"<div class='meta'>{html.escape(' · '.join(meta_bits))}</div>"
            items.append(frag)
        if items:
            block_html = "<h2>实验笔记</h2>" + "".join(items)

    auto_js = "<script>window.addEventListener('load', () => window.print());</script>" if auto else ""
    page = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
  @page {{ size: A4; margin: 16mm; }}
  body {{ font: 12px/1.65 "Microsoft YaHei", system-ui, sans-serif; color: #171a1f; }}
  h1 {{ font-size: 19px; margin: 0 0 2px; }}
  .sub {{ color: #69707d; font-size: 11px; margin-bottom: 12px; }}
  .hero {{ display: flex; gap: 16px; align-items: flex-start; margin: 10px 0 14px; }}
  .hero svg {{ width: 300px; height: auto; }}
  table.info {{ border-collapse: collapse; font-size: 11.5px; min-width: 240px; }}
  table.info th {{ text-align: left; color: #69707d; font-weight: 400; padding: 2px 12px 2px 0; white-space: nowrap; }}
  table.grid {{ border-collapse: collapse; width: 100%; font-size: 11px; margin: 4px 0 10px; }}
  table.grid th, table.grid td {{ border: 1px solid #d9dde4; padding: 3px 6px; text-align: left; }}
  h2 {{ font-size: 12.5px; margin: 14px 0 4px; padding-bottom: 2px; border-bottom: 1px solid #e6e8ec; }}
  .pre {{ white-space: pre-wrap; margin: 0; }}
  .meta {{ color: #8a94a2; font-size: 10.5px; text-align: right; margin: 1px 0 8px; }}
  .bar {{ position: fixed; right: 18px; top: 14px; }}
  .bar button {{ font: inherit; padding: 6px 14px; border: 1px solid #d9dde4; background: #fff; border-radius: 6px; cursor: pointer; }}
  @media print {{ .bar {{ display: none; }} }}
</style>{auto_js}</head>
<body>
<div class="bar"><button onclick="window.print()">打印</button></div>
<h1>{html.escape(title)}</h1>
<div class="sub">{html.escape(str(rec.get('collection_path') or ''))} · {'反应' if kind == 'reaction' else '药剂'} · 更新 {html.escape(str(rec.get('updated') or ''))}</div>
<div class="hero">
  <div>{svg}</div>
  <table class="info">{''.join(rows)}</table>
</div>
{comp_html}{proc_html}{block_html}{note_html}
</body></html>"""
    return HTMLResponse(page)
