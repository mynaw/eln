# -*- coding: utf-8 -*-
"""笔记块内容的安全读取/归一化。

``blocks.content`` 是历史自由格式 JSON 字典；正常 UI 写入字符串字段，但旧数据、
手写数据或 API 客户端可能写入列表/数字/对象等类型。打印与导出（PDF/DOCX/MD）
不应因为一个坏块 500，也不能把同一记录的其余块一起弄丢。

本模块只做「永不抛异常」的类型归一化：合法字符串原样保留，其它类型转成可读
文本；表格的 cols/rows 统一成字符串列表，供打印/导出/打包共用。
"""
from __future__ import annotations

import json


def as_text(value) -> str:
    """任意 JSON 值 → 可显示字符串；字符串原样返回，容器用 JSON 文本。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (dict, list, tuple, set)):
        try:
            if isinstance(value, set):
                value = sorted(value, key=str)
            return json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            pass
    try:
        return str(value)
    except Exception:                          # noqa: BLE001
        return ""


def as_columns(value) -> list[str]:
    """表格表头：list/tuple → 字符串列表；标量 → 单列表头；空值 → []。"""
    if isinstance(value, (list, tuple)):
        return [as_text(x) for x in value]
    if value is None or value == "":
        return []
    return [as_text(value)]


def as_rows(value, ncols: int) -> list[list[str]]:
    """表格行：仅接受 list/tuple 容器；标量行/空行安全转成单格或空行。"""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[list[str]] = []
    for row in value:
        if isinstance(row, (list, tuple)):
            cells = [as_text(x) for x in row]
        else:
            cells = [as_text(row)]
        if ncols > len(cells):
            cells += [""] * (ncols - len(cells))
        out.append(cells)
    return out


def parse_content(content) -> dict:
    """DB 的 JSON 字符串 / 已解析 dict → dict；损坏/非 dict → {}。"""
    if isinstance(content, dict):
        return content
    if isinstance(content, (bytes, bytearray)):
        try:
            content = content.decode("utf-8", "replace")
        except Exception:                      # noqa: BLE001
            return {}
    if not isinstance(content, str):
        return {}
    try:
        parsed = json.loads(content or "{}")
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def view(kind, content, step_no: int | None = None) -> dict:
    """把一个块归一化成 render 层可直接使用的结构。

    返回 dict 的 ``kind`` 总是归一化后的类型（step/chem/table/calc/text）。
    合法内容保持原有展示语义；任何字段类型异常都降级为可读字符串，不抛异常。
    """
    ct = parse_content(content)
    k = as_text(kind) or "text"

    if k == "step":
        title = as_text(ct.get("title")).strip() or "未命名"
        time = as_text(ct.get("time")).strip()
        body = as_text(ct.get("body")).strip()
        done = bool(ct.get("done"))
        n = int(step_no) if isinstance(step_no, int) and step_no > 0 else 1
        head = f"步骤 {n} · {title}" + ("（已完成）" if done else "")
        bits = [head]
        if time:
            bits.append(f"用时：{time}")
        if body:
            bits.append(body)
        return {"kind": "step", "title": title, "done": done, "time": time,
                "duration": time, "body": body, "head": head,
                "text": "\n".join(bits)}

    if k == "chem":
        caption = as_text(ct.get("caption")).strip()
        smiles = as_text(ct.get("smiles")).strip()
        text = " · ".join(x for x in (caption, smiles) if x)
        return {"kind": "chem", "caption": caption, "smiles": smiles, "text": text}

    if k == "table":
        cols = as_columns(ct.get("cols"))
        rows = as_rows(ct.get("rows"), len(cols))
        return {"kind": "table", "cols": cols, "rows": rows}

    if k == "calc":
        expr = as_text(ct.get("expr")).strip()
        result = as_text(ct.get("result")).strip()
        note = as_text(ct.get("note")).strip()
        bits = []
        if expr:
            bits.append(expr)
        if result:
            bits.append(f"→ {result}")
        if note:
            bits.append(note)
        return {"kind": "calc", "expr": expr, "result": result, "note": note,
                "text": "\n".join(bits).strip()}

    text = as_text(ct.get("md")).strip()
    return {"kind": "text", "text": text, "md": text}


def _scalar(v) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def ui_safe(kind, content) -> dict:
    """给前端详情的块 content：合法结构原样保留，坏类型才归一化。

    前端 BlocksSection 直接对 content 做 ``x.trim()``、``cols.map`` 等操作；
    旧数据/API 客户端写入坏类型时，不应让整个反应详情白屏。返回的 dict 对
    合法内容与旧行为完全一致（不增字段），坏内容则映射成字符串/列表形态。
    """
    raw = parse_content(content)
    k = as_text(kind) or "text"
    if k == "step":
        if _scalar(raw.get("title")) and _scalar(raw.get("time")) and \
                _scalar(raw.get("body")) and _scalar(raw.get("done")):
            return raw
        v = view(k, raw)
        return {"title": v["title"], "time": v["time"], "body": v["body"], "done": v["done"]}
    if k == "chem":
        if _scalar(raw.get("caption")) and _scalar(raw.get("smiles")):
            return raw
        v = view(k, raw)
        return {"caption": v["caption"], "smiles": v["smiles"]}
    if k == "table":
        cols, rows = raw.get("cols"), raw.get("rows")
        cols_ok = cols is None or (
            isinstance(cols, (list, tuple)) and all(_scalar(x) for x in cols))
        rows_ok = rows is None or (
            isinstance(rows, (list, tuple))
            and all(isinstance(r, (list, tuple)) and all(_scalar(x) for x in r) for r in rows))
        if cols_ok and rows_ok:
            return raw
        v = view(k, raw)
        return {"cols": v["cols"], "rows": v["rows"]}
    if k == "calc":
        if _scalar(raw.get("expr")) and _scalar(raw.get("result")) and _scalar(raw.get("note")):
            return raw
        v = view(k, raw)
        return {"expr": v["expr"], "result": v["result"], "note": v["note"]}
    # text 与未知 kind：前端 MarkdownLite 只接受字符串 md。
    if raw.get("md") is None or isinstance(raw.get("md"), str):
        return raw
    return {"md": view(k, raw)["text"]}
