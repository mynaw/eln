# -*- coding: utf-8 -*-
"""Append-only 审计日志与哈希链完整性校验。

每条记录的 hash = SHA256(ts|actor|action|kind|oid|summary|before|after|prev_hash)，
prev_hash 指向上一条，任何删除/改写都会导致链断裂被 verify() 检出。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from . import auth

MAX_SUMMARY_FIELDS = 24
_ANCHOR_KEY = "audit_anchor"


def _actor() -> str:
    try:
        me = auth.current()
        if me and me.get("name"):
            return str(me["name"])
    except Exception:                           # noqa: BLE001
        pass
    return "local"


def _json(obj: Any) -> str | None:
    if obj is None:
        return None
    if isinstance(obj, str):
        return obj
    def clip(v):
        if isinstance(v, str) and len(v) > 400:
            return v[:400] + "…"
        if isinstance(v, (bytes, bytearray)):
            return f"<{len(v)} bytes>"
        return v
    if isinstance(obj, dict):
        obj = {k: clip(v) for k, v in list(obj.items())[:MAX_SUMMARY_FIELDS]}
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def _calc(ts: str, actor: str, action: str, kind: str | None, oid: int | None,
          summary: str, before: str | None, after: str | None,
          prev_hash: str | None) -> str:
    raw = "|".join("" if x is None else str(x) for x in (
        ts, actor, action, kind or "", oid if oid is not None else "",
        summary, before or "", after or "", prev_hash or ""))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read_anchor(conn) -> dict | None:
    try:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (_ANCHOR_KEY,)).fetchone()
    except Exception:                           # noqa: BLE001 — 老库还没有 meta
        return None
    if not row:
        return None
    try:
        data = json.loads(row[0] if not hasattr(row, "keys") else row["value"])
    except (ValueError, TypeError, KeyError):
        return None
    return data if isinstance(data, dict) else None


def _write_anchor(conn) -> None:
    """把当前链尾（id/hash/条数）写入 meta.audit_anchor。

    哈希链本身只能发现“中间被改/被删”；若有人把最后 N 条删掉（或整表清空），
    剩余行的链仍然自洽。锚点让 verify 能发现计数/链尾与上次写入不一致。
    这是同库锚点，只防意外/局部删改；有数据库写权限的人仍可同时改锚点。
    """
    head = conn.execute(
        "SELECT id, hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    count = int(conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0])
    blob = json.dumps({
        "id": head[0] if head else None,
        "hash": head[1] if head else None,
        "count": count,
    }, sort_keys=True)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (_ANCHOR_KEY, blob))


def append(conn, action: str, kind: str | None = None, oid: int | None = None,
           summary: str = "", before: Any = None, after: Any = None,
           actor: str | None = None, in_transaction: bool = False) -> int:
    """写入一条审计记录；不改业务数据，调用方在事务内/后均可。"""
    was_in_tx = conn.in_transaction
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    who = actor or _actor()
    b, a = _json(before), _json(after)
    row = conn.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = row[0] if row else None
    h = _calc(ts, who, action, kind, oid, summary, b, a, prev)
    cur = conn.execute(
        "INSERT INTO audit_log (ts, actor, action, kind, oid, summary, before, after, prev_hash, hash) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (ts, who, action, kind, oid, summary, b, a, prev, h))
    _write_anchor(conn)
    # 直接 conn.execute 不会自动提交（Store.run 才提交）；外层已在事务中则不抢提交。
    if not was_in_tx:
        conn.commit()
    return cur.lastrowid


def verify(conn) -> dict:
    """逐条重算哈希与链式指针，并与锚点比对，返回完整性结果。

    锚点能发现尾部删除/清空（只看剩余行的链是看不出来的）；没有锚点的
    老库仍按链一致性返回，`anchored=False`。
    """
    rows = conn.execute(
        "SELECT id, ts, actor, action, kind, oid, summary, before, after, prev_hash, hash "
        "FROM audit_log ORDER BY id").fetchall()
    prev = None
    broken_at = None
    for r in rows:
        want = _calc(r["ts"], r["actor"], r["action"], r["kind"], r["oid"],
                     r["summary"] or "", r["before"], r["after"], r["prev_hash"])
        if r["prev_hash"] != prev or want != r["hash"]:
            broken_at = r["id"]
            break
        prev = r["hash"]
    anchor = _read_anchor(conn)
    if broken_at is None and anchor is not None:
        last = rows[-1] if rows else None
        head_matches = (
            (last["id"] if last else None) == anchor.get("id")
            and (last["hash"] if last else None) == anchor.get("hash")
            and len(rows) == anchor.get("count")
        )
        if not head_matches:
            broken_at = anchor.get("id")
            if broken_at is None and rows:
                broken_at = rows[-1]["id"]
    return {"ok": broken_at is None, "count": len(rows), "broken_at": broken_at,
            "anchored": anchor is not None}
