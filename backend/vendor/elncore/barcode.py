# -*- coding: utf-8 -*-
"""条码/二维码：基于 reportlab 矢量生成，无额外依赖。

二维码内容为**人类可读文本**（药剂/反应名称 + 关键信息 + 定位短码），
手机扫码即可直接看到试剂或反应是什么，不依赖扫码枪；
扫码定位时从文本中提取 ELN2-S-<id> / ELN2-R-<id> 即可跳转。
Code128 窄标签仍用短码。
"""
from __future__ import annotations

import re

from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing

_EMBED = re.compile(r"ELN2[\-_:]([SR])[\-_:](?P<id>\d+)", re.I)
_PAT = re.compile(r"^ELN2[\-_:]([SR])[\-_:](?P<id>\d+)", re.I)
_SHORT = re.compile(r"^([SR])[\-_:](?P<id>\d+)", re.I)


def short_code(kind: str, oid: int) -> str:
    return f"ELN2-{'R' if str(kind).startswith('reaction') else 'S'}-{oid}"


def payload(kind: str, oid: int, inchikey: str | None = None, short: bool = False) -> str:
    """兼容旧调用：机器短码（Code128 使用）。"""
    k = "R" if str(kind).startswith("reaction") else "S"
    if short:
        return f"ELN2-{k}-{oid}"
    ik = (inchikey or "").split("-")[0][:14]
    return f"ELN2:{k}:{oid}" + (f":{ik}" if ik else "")


def text_from_record(rec: dict, kind: str | None = None) -> str:
    """由一条药剂/反应记录生成扫码后可读的文本（2–3 行）。"""
    k = kind or rec.get("_kind") or ("reaction" if "title" in rec and "name" not in rec else "sample")
    oid = rec.get("id") or rec.get("_oid")
    code = short_code(k, oid)
    if str(k).startswith("reaction"):
        title = (rec.get("title") or "").strip()
        prefix = (rec.get("code") or "").strip()
        head = f"{prefix} {title}".strip() or f"反应 #{oid}"
        lines = ["反应：" + head[:48]]
        meta = []
        if rec.get("yield_pct") is not None:
            try:
                meta.append(f"产率 {float(rec['yield_pct']):g}%")
            except (TypeError, ValueError):
                pass
        if rec.get("conditions"):
            meta.append(str(rec["conditions"]).replace("\n", " ")[:48])
        if meta:
            lines.append(" · ".join(meta))
        lines.append(code)
        return "\n".join(lines)
    name = (rec.get("name") or "").strip()
    prefix = (rec.get("code") or "").strip()
    head = f"{prefix} {name}".strip() or f"药剂 #{oid}"
    lines = ["药剂：" + head[:48]]
    meta = []
    if rec.get("formula"):
        meta.append(str(rec["formula"])[:40])
    if rec.get("mw") not in (None, ""):
        try:
            meta.append(f"MW {float(rec['mw']):.2f}")
        except (TypeError, ValueError):
            pass
    if rec.get("cas"):
        meta.append(f"CAS {rec['cas']}")
    if rec.get("amount") not in (None, ""):
        meta.append(f"存量 {rec['amount']}{rec.get('unit') or 'g'}")
    if rec.get("location_path"):
        meta.append(str(rec["location_path"])[:30])
    if meta:
        lines.append(" · ".join(meta))
    smi = (rec.get("smiles") or "").strip()
    if smi and len(smi) <= 90:
        lines.append("SMILES: " + smi)
    elif rec.get("inchikey"):
        lines.append("InChIKey: " + str(rec["inchikey"]).split("-")[0][:14])
    lines.append(code)
    return "\n".join(lines)


def qr_text(conn, kind: str, oid: int) -> str:
    """从只读连接查记录并生成可读二维码文本。"""
    if str(kind).startswith("reaction"):
        row = conn.execute(
            "SELECT id, code, title, conditions, yield_pct FROM reactions WHERE id=?", (oid,)
        ).fetchone()
        if row is None:
            raise KeyError(f"反应 #{oid} 不存在")
        return text_from_record(dict(row), "reaction")
    row = conn.execute(
        "SELECT id, code, name, formula, mw, cas, amount, unit, location_path, smiles, inchikey "
        "FROM samples WHERE id=?", (oid,)
    ).fetchone()
    if row is None:
        raise KeyError(f"药剂 #{oid} 不存在")
    return text_from_record(dict(row), "sample")


def parse_code(text: str | None, default_kind: str = "sample") -> dict:
    """解析扫码内容 → {ok, kind, id, label}；支持可读文本中提取短码。"""
    s = (text or "").strip()
    if not s:
        return {"ok": False, "message": "扫码内容为空"}
    m = _PAT.match(s) or _SHORT.match(s) or _EMBED.search(s)
    if m:
        kind = "reaction" if m.group(1).upper() == "R" else "sample"
        return {"ok": True, "kind": kind, "id": int(m.group("id")),
                "label": f"{'反应' if kind == 'reaction' else '药剂'} #{m.group('id')}"}
    if s.isdigit():
        kind = "reaction" if str(default_kind).startswith("reaction") else "sample"
        return {"ok": True, "kind": kind, "id": int(s),
                "label": f"{'反应' if kind == 'reaction' else '药剂'} #{s}"}
    return {"ok": False, "message": "无法识别的条码内容（应为含 ELN2-S-<id> / ELN2-R-<id> 的文本或记录编号）"}


def qr_drawing(kind: str, oid: int, inchikey: str | None = None,
               size: float = 120, text: str | None = None) -> Drawing:
    d = Drawing(size, size)
    margin = max(2.0, size * 0.03)
    inner = size - 2 * margin
    # QrCodeWidget.draw() 以 barWidth/barHeight 为实际边长、x/y 为左下角起点；
    # 必须显式设置，否则固定用默认 32mm(≈90px)，在画布里缩在左下角一大片空白。
    w = qr.QrCodeWidget(text if text is not None else payload(kind, oid, inchikey),
                        x=margin, y=margin, barWidth=inner, barHeight=inner, barBorder=2)
    d.add(w)
    return d


def qr_svg(kind: str, oid: int, inchikey: str | None = None,
           size: float = 120, text: str | None = None) -> str:
    return renderSVG.drawToString(qr_drawing(kind, oid, inchikey, size, text))


def draw_on_pdf(c, kind: str, oid: int, x: float, y: float,
                code_type: str = "qr", inchikey: str | None = None,
                size: float = 16 * 2.83465, text: str | None = None) -> None:
    """在 reportlab PDF canvas 上绘制二维码或 Code128 条码。"""
    if code_type == "barcode":
        b = code128.Code128(short_code(kind, oid),
                            barHeight=size * 0.62, barWidth=0.28)
        b.drawOn(c, x, y + size * 0.2)
    else:
        renderPDF.draw(qr_drawing(kind, oid, inchikey, size, text), c, x, y)
