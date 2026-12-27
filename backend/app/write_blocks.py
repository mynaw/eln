# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

import json

from fastapi import HTTPException
from pydantic import BaseModel
from .service import guard_unlocked, open_store, require_owner
from .write_common import Owner, _content_json, router


class BlockIn(BaseModel):
    owner_type: Owner
    owner_id: int
    kind: str = "text"
    content: dict | None = None
    md: str | None = None


class BlockPatch(BaseModel):
    kind: str | None = None
    content: dict | None = None
    md: str | None = None



@router.post("/blocks")
def add_block(p: BlockIn) -> dict:
    with open_store() as (st, _):
        require_owner(st, p.owner_type, p.owner_id)
        guard_unlocked(st, p.owner_type, p.owner_id)
        with st.transaction():
            st.save_snapshot(p.owner_type, p.owner_id, "save")
            bid = st.add_block(p.owner_type, p.owner_id, p.kind, _content_json(p))
    return {"ok": True, "id": bid}


@router.patch("/blocks/{bid}")
def patch_block(bid: int, p: BlockPatch) -> dict:
    with open_store() as (st, _):
        row = st.block(bid)
        if row is None:
            raise HTTPException(404, "笔记块不存在")
        guard_unlocked(st, row["owner_type"], row["owner_id"])
        content = json.dumps(p.content, ensure_ascii=False) if p.content is not None else (
            json.dumps({"md": p.md or ""}, ensure_ascii=False) if p.md is not None else None
        )
        with st.transaction():
            st.save_snapshot(row["owner_type"], row["owner_id"], "save")
            st.update_block(bid, content=content, kind=p.kind)
    return {"ok": True}


@router.delete("/blocks/{bid}")
def remove_block(bid: int) -> dict:
    with open_store() as (st, _):
        row = st.block(bid)
        if row is None:
            return {"ok": True}
        guard_unlocked(st, row["owner_type"], row["owner_id"])
        with st.transaction():
            st.save_snapshot(row["owner_type"], row["owner_id"], "save")
            st.delete_block(bid)
    return {"ok": True}


# ---------------------------------------------------------------- 定稿

class LockIn(BaseModel):
    kind: Owner
    id: int
    locked: bool = True


@router.post("/lock")
def set_lock(p: LockIn) -> dict:
    with open_store() as (st, _):
        exists = st.one(
            f"SELECT id FROM {'samples' if p.kind == 'sample' else 'reactions'} WHERE id=?",
            (p.id,))
        if exists is None:
            raise HTTPException(404, "记录不存在")
        if not p.locked:
            # 2026-12-19：不能通过普通定稿开关绕过归档密码解除签名保护
            sig = st.one(
                "SELECT status FROM record_signatures WHERE owner_type=? AND owner_id=?"
                " ORDER BY id DESC LIMIT 1", (p.kind, p.id))
            if sig and sig["status"] == "signed":
                raise HTTPException(423, "该记录已签名归档，请使用「解锁」并输入归档密码")
        with st.transaction():
            st.set_locked(p.kind, p.id, p.locked)
            if p.locked:
                st.save_snapshot(p.kind, p.id, "finalize")   # 定稿时留一份快照
    return {"ok": True, "locked": p.locked}
