# -*- coding: utf-8 -*-
"""SQLite 连接与行转换（库路径由 config.db_path() 决定，默认 data/eln.db）。

本项目自有库，2026-11-25 起已从 22_ELN 独立复制一份；不再是只读，
写操作统一走 store.Store（见 service.open_store）。账户模式按请求切库。
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .config import db_path


def connect() -> sqlite3.Connection:
    path = db_path()
    if not path.exists():
        raise FileNotFoundError(f"找不到数据库：{path}")
    # 用 as_uri() 生成合规 file:// URI（对空格/#/? 等做百分号转义）
    uri = path.resolve().as_uri() + "?mode=ro"
    # check_same_thread=False：FastAPI 把同步依赖和端点分派到不同线程，
    # 每个请求各自持有一条连接，不存在并发共享，所以放开线程限制是安全的。
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=3.0, check_same_thread=False)
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
    except sqlite3.Error as exc:
        # 只有「只读打不开」（权限/URI 模式不被支持）才回退到可写连接 + query_only；
        # 其余错误（库损坏/被锁等）直接抛出，不再悄悄换成可写连接
        msg = str(exc).lower()
        if "readonly" not in msg and "unable to open" not in msg:
            raise
        conn = sqlite3.connect(path, timeout=3.0, check_same_thread=False)
        conn.execute("PRAGMA query_only=ON")
    conn.row_factory = sqlite3.Row
    return conn


def rows(cur) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def one(cur) -> dict[str, Any] | None:
    r = cur.fetchone()
    return dict(r) if r else None


def loads(text: str | None, default=None):
    """blocks.content 是 JSON 字符串，解析失败就给默认值，不抛。"""
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default
