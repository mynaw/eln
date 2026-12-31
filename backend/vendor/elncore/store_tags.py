# -*- coding: utf-8 -*-
"""记录标签（samples.tags / reactions.tags）的统一解析与导出文本。

标签以 JSON 数组存库：[{"name": "成功", "color": "#22c55e"}, ...]。界面、检索、
PDF/DOCX/Markdown/.eln/打印页/标准元数据导出都通过这里取名称，避免各自漏读。
"""
from __future__ import annotations

import json


def tag_names(raw) -> list[str]:
    """把 tags 列解析成去重、保持顺序的中文名称列表；坏数据返回空列表。"""
    if not raw:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            arr = json.loads(text)
        except (ValueError, TypeError):
            # 像 JSON 却解析失败 → 视为坏数据；纯文本（旧数据/人工写入）按逗号拆
            if text[:1] in "[{":
                return []
            arr = [x for x in text.replace("，", ",").split(",")]
    elif isinstance(raw, (list, tuple)):
        arr = list(raw)
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in arr:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
        else:
            name = str(item or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def tag_text(raw, sep: str = "、") -> str:
    """标签名称拼成导出显示文本，如「成功、反应不完全」。"""
    return sep.join(tag_names(raw))
