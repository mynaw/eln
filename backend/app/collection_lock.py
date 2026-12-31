# -*- coding: utf-8 -*-
"""库级锁定：单个库一键定稿/解锁，或批量签名归档。

2026-12-30：合成流程结束后常需把整个库封存，之后又可能恢复编辑。
  * 定稿锁定（sign=False）：给库内所有记录置 locked=1 并留 finalize 快照，
    一键解锁即恢复编辑，无需密码，防误改但不防篡改。
  * 签名归档（sign=True）：逐条写 SHA-256 内容哈希与签名，解锁单条需归档密码，
    与 sign_api 的单条签名完全兼容（verify 能检出篡改）。
  * 库解锁不会绕过单条正式签名：已签名记录仍须用归档密码逐条解锁。

[子库功能已注释 2026-12-30，原说明保留]
  * 定稿锁定（sign=False）：给库及子库内所有记录置 locked=1 并留 finalize 快照。
  * 子库继承父库锁定：库自身或任一祖先 locked=1 时，禁止在该库新增/移动/改名/删除。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from . import audit, config
from .service import open_store, signed_status
from .sign_api import _content_hash, _current_name, _scope
from .write_common import router


def subtree_ids(st, cid: int, kind: str) -> list[int]:
    """返回库 cid 及其同类型全部子孙库 id（带防环保护）。

    新建子库入口已关闭，但旧库/旧备份可能留有 parent_id；锁定、解锁与删库
    仍需按完整子树处理，避免存量子库被漏锁或在删父库时被级联误删。
    """
    ids: list[int] = []
    seen = {cid}
    frontier = [cid]
    while frontier:
        cur = frontier.pop()
        ids.append(cur)
        for r in st.q("SELECT id FROM collections WHERE parent_id=? AND kind=?", (cur, kind)):
            if r["id"] not in seen:
                seen.add(r["id"])
                frontier.append(r["id"])
    return ids

def is_locked_chain(st, cid: int | None) -> bool:
    """库自身或任一祖先是否锁定（兼容存量 parent_id 子库）。"""
    seen: set[int] = set()
    while cid is not None and cid not in seen:
        seen.add(cid)
        row = st.one("SELECT locked, parent_id FROM collections WHERE id=?", (cid,))
        if row is None:
            return False
        if row["locked"]:
            return True
        cid = row["parent_id"]
    return False


def guard_collection_unlocked(st, cid: int | None) -> None:
    """写入口统一守卫：锁定库不允许新增记录、移入记录或调整库结构。"""
    if cid is not None and is_locked_chain(st, cid):
        raise HTTPException(423, "该库已锁定，请先解锁本库")


class CollectionLockIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    locked: bool = True
    sign: bool = False             # True = 批量签名归档；False = 普通定稿锁定
    archive_pw: str = ""           # 首次签名时设置归档密码（至少 SIGN_PW_MIN 位）
    meaning: str = "作者"           # 签名含义：作者 / 复核 / 批准
    note: str | None = None


@router.post("/collections/{cid}/lock")
def set_collection_lock(cid: int, p: CollectionLockIn) -> dict:
    """一键锁定/解锁一个库，支持定稿或正式签名归档。"""
    if p.sign and p.meaning not in ("作者", "复核", "批准"):
        raise HTTPException(400, "签名含义只能是「作者」「复核」「批准」")
    scope = _scope()
    signer = _current_name()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with open_store() as (st, _):
        row = st.one("SELECT id, name, kind, parent_id, locked, is_default FROM collections WHERE id=?", (cid,))
        if row is None:
            raise HTTPException(404, "库不存在")
        kind = row["kind"] or "reaction"
        if row["is_default"]:
            raise HTTPException(400, "默认库不进行锁定或签名归档")
        table = "samples" if kind == "sample" else "reactions"
        cids = subtree_ids(st, cid, kind)
        ph = ",".join("?" for _ in cids)
        recs = st.q(
            f"SELECT id, {'name' if kind == 'sample' else 'title'} AS title "
            f"FROM {table} WHERE collection_id IN ({ph}) ORDER BY id", cids)

        if p.locked:
            need_pw = False
            if p.sign:
                if not config.sign_pw_hash(scope) and len(p.archive_pw) < config.SIGN_PW_MIN:
                    raise HTTPException(
                        400, f"首次批量签名请设置归档密码（至少 {config.SIGN_PW_MIN} 位），解锁时要用")
                need_pw = not bool(config.sign_pw_hash(scope))
            n_done = 0
            n_skip = 0
            with st.transaction():
                for r in recs:
                    oid = r["id"]
                    if p.sign:
                        sig = st.one(
                            "SELECT status FROM record_signatures WHERE owner_type=? AND owner_id=?"
                            " ORDER BY id DESC LIMIT 1", (kind, oid))
                        if sig and sig["status"] == "signed":
                            n_skip += 1
                            continue
                        digest = _content_hash(st.conn, kind, oid)
                        st.run(
                            "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                            "content_hash,status,reason,meaning,tsa_token,tsa_url,tsa_gen_time) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (kind, oid, signer, now, digest, "signed", p.note or "",
                             p.meaning, None, None, None))
                        st.set_locked(kind, oid, True)
                        st.save_snapshot(kind, oid, "sign")
                        audit.append(
                            st.conn, "sign", kind, oid,
                            f"库级批量签名（{row['name']}）：{p.meaning}签名：{signer}",
                            after={"meaning": p.meaning, "signer": signer,
                                   "content_hash": digest, "tsa": "local"})
                        n_done += 1
                    else:
                        if st.is_locked(kind, oid) or signed_status(st, kind, oid):
                            n_skip += 1
                            continue
                        st.set_locked(kind, oid, True)
                        st.save_snapshot(kind, oid, "finalize")
                        audit.append(st.conn, "lock", kind, oid,
                                     f"库级定稿锁定（{row['name']}）",
                                     after={"locked": True})
                        n_done += 1
                st.run("UPDATE collections SET locked=1 WHERE id=?", (cid,))
                # [子库功能已注释] 原文案：f"（含子库 {len(cids) - 1} 个，{'签名归档' if p.sign else '定稿'} {n_done} 条）"
                audit.append(
                    st.conn, "collection_lock", "collection", cid,
                    f"锁定{kind}库 #{cid} {row['name']}"
                    f"（{'签名归档' if p.sign else '定稿'} {n_done} 条）",
                    after={"locked": 1, "sign": p.sign, "records": n_done})
            if p.sign and need_pw:
                config.set_sign_pw(p.archive_pw, scope)
            return {"ok": True, "locked": True, "signed": p.sign,
                    "records": n_done, "skipped": n_skip,
                    "collections": len(cids), "pw_set": bool(config.sign_pw_hash(scope))}

        n_done = 0
        n_signed = 0
        with st.transaction():
            for r in recs:
                oid = r["id"]
                if signed_status(st, kind, oid):
                    n_signed += 1
                    continue
                if st.is_locked(kind, oid):
                    st.set_locked(kind, oid, False)
                    audit.append(st.conn, "unlock", kind, oid,
                                 f"库级解锁（{row['name']}）",
                                 after={"locked": False})
                    n_done += 1
            st.run("UPDATE collections SET locked=0 WHERE id=?", (cid,))
            audit.append(
                st.conn, "collection_unlock", "collection", cid,
                f"解锁{kind}库 #{cid} {row['name']}（解锁 {n_done} 条，"
                f"已签名保留 {n_signed} 条）",
                after={"locked": 0, "records": n_done, "signed_kept": n_signed})
        return {"ok": True, "locked": False, "records": n_done,
                "skipped_signed": n_signed, "collections": len(cids)}
