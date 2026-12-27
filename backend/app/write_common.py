# -*- coding: utf-8 -*-
"""写接口：集合、药剂、反应、组成、附件、笔记块、定稿锁。

设计约束
  * 所有写操作过 store.Store，语义与 22_ELN 桌面端一致。
  * 已定稿（locked）的记录一律 423，和旧版一样，解锁后才能改。
  * 附件仍按「集合/反应/文件」三级目录落盘，由 store.import_attachment 负责。
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import tempfile
import threading
import time
from collections import Counter
from typing import Literal

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from . import auth
from .service import guard_unlocked, open_store, signed_status, structure_fields

router = APIRouter(prefix="/api")

Owner = Literal["sample", "reaction"]


# ---------------------------------------------------------------- 集合

def _normalize_tags(tags: list[dict]) -> str:
    """把标签数组规范成 JSON 字符串：校验 name/color、去重、限 20 个。

    颜色只接受 #rrggbb（前端色板给的就是这个格式），避免脏数据进库。
    """
    import json
    import re
    out: list[dict] = []
    seen: set[str] = set()
    for t in tags:
        name = str(t.get("name") or "").strip()[:24]
        color = str(t.get("color") or "#3b82f6")
        if not name or name in seen:
            continue
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = "#3b82f6"
        seen.add(name)
        out.append({"name": name, "color": color.lower()})
        if len(out) >= 20:
            break
    return json.dumps(out, ensure_ascii=False)

def _normalize_anomer(value) -> str:
    """端基构型字段：只接受空 / α / β（兼容 alpha、beta、a、b 写法），其余 400。"""
    s = str(value or "").strip()
    key = s.lower().rstrip("-")
    if key in ("", "none", "未知", "未指定", "-"):
        return ""
    if key in ("α", "a", "alpha"):
        return "α"
    if key in ("β", "b", "beta"):
        return "β"
    raise HTTPException(400, "端基构型只能是 α 或 β")


def _content_json(p) -> str:
    if p.content is not None:
        return json.dumps(p.content, ensure_ascii=False)
    return json.dumps({"md": p.md or ""}, ensure_ascii=False)

# 附件上传限制与一次性授权状态（body_limit.py / 测试引用）
_UPLOAD_AUTH_TTL = 120.0
_UPLOAD_AUTH_MAX = 256
_UPLOAD_LOCK = threading.Lock()
_UPLOAD_AUTHS: dict[str, dict] = {}
