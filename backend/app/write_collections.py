# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel
from .service import open_store, signed_status
from .write_common import router


class CollectionIn(BaseModel):
    name: str
    parent_id: int | None = None


class CollectionPatch(BaseModel):
    name: str | None = None
    parent_id: int | None = None


@router.post("/collections")
def create_collection(p: CollectionIn) -> dict:
    name = p.name.strip()
    if not name:
        raise HTTPException(400, "集合名不能为空")
    if name in (".", "..") or not name.rstrip(". "):
        raise HTTPException(400, "集合名不能是 . 或 ..（会破坏导出压缩包目录）")
    with open_store() as (st, _):
        cid = st.add_collection(name, p.parent_id)
    return {"ok": True, "id": cid}


@router.patch("/collections/{cid}")
def patch_collection(cid: int, p: CollectionPatch) -> dict:
    with open_store() as (st, _):
        row = st.one("SELECT id FROM collections WHERE id=?", (cid,))
        if row is None:
            raise HTTPException(404, "集合不存在")
        if p.name is not None:
            name = p.name.strip()
            if not name:
                raise HTTPException(400, "集合名不能为空")
            if name in (".", "..") or not name.rstrip(". "):
                raise HTTPException(400, "集合名不能是 . 或 ..（会破坏导出压缩包目录）")
            st.rename_collection(cid, name)
        if "parent_id" in p.model_fields_set:
            parent = p.parent_id
            if parent == cid:
                raise HTTPException(400, "不能挂到自己下面")
            # 防环：新父级的祖先链里不能有自己
            cur, hops = parent, 0
            while cur and hops < 20:
                if cur == cid:
                    raise HTTPException(400, "不能挂到自己的子集合下面")
                above = st.one("SELECT parent_id FROM collections WHERE id=?", (cur,))
                cur = above["parent_id"] if above else None
                hops += 1
            st.run("UPDATE collections SET parent_id=? WHERE id=?", (parent, cid))
    return {"ok": True}


@router.delete("/collections/{cid}")
def remove_collection(cid: int) -> dict:
    """删集合：记录移到默认集合、子集合上提，绝不产生孤儿。

    这里没有直接调 store.delete_collection：22_ELN 那版在「删的正好是默认集合」时
    把 sqlite3.Row 当成 id 绑定（TypeError），我们按同样语义自己做一遍。
    """
    with open_store() as (st, _):
        if st.one("SELECT id FROM collections WHERE id=?", (cid,)) is None:
            return {"ok": True}
        # 已定稿/已签名反应不允许因为「删集合」而被悄悄改归属（签名哈希包含 collection_id）
        # 药剂是全局库，不归属集合，无需检查或搬迁
        blocked_records = []
        for r in st.q("SELECT id, title FROM reactions WHERE collection_id=?", (cid,)):
            if st.is_locked("reaction", r["id"]) or signed_status(st, "reaction", r["id"]):
                blocked_records.append(f"反应#{r['id']} {r['title']}")
        # 防御旧库/旧快照残留：药剂已统一 collection_id=NULL；若仍有带归属且
        # 已定稿/已签名的样品，同样不能因删集合被外键改写（签名哈希已排除
        # collection_id，但定稿内容仍不应被静默改动）。
        try:
            for s in st.q("SELECT id, name FROM samples WHERE collection_id=?", (cid,)):
                if st.is_locked("sample", s["id"]) or signed_status(st, "sample", s["id"]):
                    blocked_records.append(f"样品#{s['id']} {s['name']}")
        except Exception:
            pass
        if blocked_records:
            raise HTTPException(
                409, "集合内仍有已定稿/已签名记录，请先解锁或移出后再删除：" +
                "、".join(blocked_records[:5]))
        # 2026-12-19：先算 cid 的整棵子树（含自己）。搬迁目标不能落在这棵子树里，
        # 否则「子集合上提」会把某个后代挂到自己下面 → parent_id 成环。
        blocked = {cid}
        frontier = [cid]
        while frontier:
            cur = frontier.pop()
            for r in st.q("SELECT id FROM collections WHERE parent_id=?", (cur,)):
                if r["id"] not in blocked:
                    blocked.add(r["id"])
                    frontier.append(r["id"])
        default = st.default_collection_id()
        target = default if default not in blocked else None
        if target is None:
            alt = next((r["id"] for r in st.q("SELECT id FROM collections ORDER BY id")
                        if r["id"] not in blocked), None)
            target = alt if alt is not None else st.add_collection("我的实验")
        with st.transaction():
            st.run("UPDATE reactions SET collection_id=? WHERE collection_id=?", (target, cid))
            st.run("UPDATE collections SET parent_id=? WHERE parent_id=?", (target, cid))
            st.run("DELETE FROM collections WHERE id=?", (cid,))
    return {"ok": True}


# ---------------------------------------------------------------- 药剂
