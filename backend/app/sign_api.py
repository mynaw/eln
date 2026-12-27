# -*- coding: utf-8 -*-
"""记录签名与只读归档：签名后内容冻结（423），输入归档密码可解锁重编辑。

数据放在共享库 record_signatures 表（22_ELN/store.py 建表）。
签名时存内容哈希；解锁后旧签名标记 unlocked，保留审计轨迹不删除。

归档密码存在 data/settings.json（PBKDF2 哈希）或环境变量 ELN_SIGN_PW，
与账户模式无关——单人使用也要输密码才能解锁。

扩展点（给后续功能接入）：
  SIGN_HOOKS: list[Callable[[str, dict], None]]
    on_sign   —— 签名后触发，payload = {kind, id, signer, hash}
    on_unlock —— 解锁后触发，payload = {kind, id, by, reason}
  后续功能（自动归档 PDF、批量报告等）只需 sign_api.SIGN_HOOKS.append(fn)，
  不必改本文件接口；钩子异常被吞掉，不影响主流程。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import auth, config
from .api import get_conn, rows
from .service import open_store

router = APIRouter(prefix="/api/sign")

# ---------------------------------------------------------------- 扩展点
Hook = Callable[[str, dict], None]
SIGN_HOOKS: list[Hook] = []


def notify(event: str, payload: dict) -> None:
    for fn in list(SIGN_HOOKS):
        try:
            fn(event, payload)
        except Exception:                          # noqa: BLE001 - 钩子不能影响主流程
            pass


# ---------------------------------------------------------------- 内容哈希
# 运行时字段不进哈希（2026-12-18 审查修复）：签名后 set_locked 会改 locked/locked_at，
# 旧版整行 SELECT * 求哈希导致签完必然对不上；created/updated 也只随时间漂移。
_VOLATILE_RECORD = {"locked", "locked_at", "updated", "created"}
_VOLATILE_SUB = {"created", "updated"}


def _strip_volatile(row: dict, drop: set[str]) -> dict:
    return {k: v for k, v in row.items() if k not in drop}


_LEGACY_UNSET = object()


def _content_hash(conn, kind: str, oid: int, legacy_collection=_LEGACY_UNSET,
                  legacy_comps: bool = False) -> str:
    """把记录主体 + 组成 + 绘制 + 块（剔除运行时字段）拼成稳定 JSON，算 sha256。

    反应的内容包含自身组分；样品（药剂）是全局库，没有反应组分。
    历史版本曾错误地把同 id 的 reaction_components 混进样品哈希，校验旧签名时
    通过 legacy_comps=True 复算旧格式，避免升级后已有样品签名全部变红。
    """
    table = "samples" if kind == "sample" else "reactions"
    rec = conn.execute(f"SELECT * FROM {table} WHERE id=?", (oid,)).fetchone()
    if rec is None:
        raise HTTPException(404, "记录不存在")
    data = _strip_volatile(dict(rec), _VOLATILE_RECORD)
    if kind == "sample":
        # 药剂是全局库：历史 collection_id 的迁移/清理不应改变签名内容。
        # 反应仍保留 collection_id（集合归属是反应业务字段）。
        data.pop("collection_id", None)
        if legacy_collection is not _LEGACY_UNSET:
            # 兼容升级前签下的旧样品签名（旧哈希包含 collection_id）。
            data["collection_id"] = legacy_collection
    if kind == "reaction" or legacy_comps:
        data["_comps"] = rows(conn.execute(
            "SELECT * FROM reaction_components WHERE reaction_id=? ORDER BY id", (oid,)))
    data["_drawings"] = [_strip_volatile(dict(r), _VOLATILE_SUB) for r in rows(conn.execute(
        "SELECT * FROM drawings WHERE owner_type=? AND owner_id=? ORDER BY id", (kind, oid)))]
    data["_blocks"] = [_strip_volatile(dict(r), _VOLATILE_SUB) for r in rows(conn.execute(
        "SELECT * FROM blocks WHERE owner_type=? AND owner_id=? ORDER BY position, id", (kind, oid)))]
    blob = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _current_name() -> str:
    u = auth.current()
    return (u or {}).get("name") or "本地用户"


def _scope() -> str:
    """归档密码作用域：账户模式按账户 id 隔离；单用户模式为空串（兼容旧设置）。"""
    return (auth.current() or {}).get("id") or ""


def _table(kind: str) -> str:
    if kind not in ("sample", "reaction"):
        raise HTTPException(400, "kind 只能是 sample / reaction")
    return "samples" if kind == "sample" else "reactions"


# ---------------------------------------------------------------- 入参
class SignIn(BaseModel):
    kind: str                 # sample / reaction
    id: int
    archive_pw: str = ""      # 首次签名时设置归档密码；已设置后可留空
    note: str | None = None


class UnsignIn(BaseModel):
    kind: str
    id: int
    password: str
    reason: str | None = None


class SignPasswordIn(BaseModel):
    old: str = ""
    new: str


# ---------------------------------------------------------------- 接口
@router.get("/status/{kind}/{oid}")
def sign_status(kind: str, oid: int, conn=Depends(get_conn)) -> dict:
    _table(kind)
    row = conn.execute(
        "SELECT * FROM record_signatures WHERE owner_type=? AND owner_id=?"
        " ORDER BY id DESC LIMIT 1", (kind, oid)).fetchone()
    pw_set = bool(config.sign_pw_hash(_scope()))
    if row is None:
        return {"ok": True, "signed": False, "pw_set": pw_set}
    d = dict(row)
    return {"ok": True, "signed": d["status"] == "signed", "pw_set": pw_set,
            "signer": d["signer"], "signed_at": d["signed_at"],
            "content_hash": d["content_hash"], "status": d["status"],
            "unlocked_by": d["unlocked_by"], "unlocked_at": d["unlocked_at"],
            "reason": d["reason"]}


@router.get("/verify/{kind}/{oid}")
def sign_verify(kind: str, oid: int, conn=Depends(get_conn)) -> dict:
    """校验当前记录内容是否仍与签名时的哈希一致（2026-12-18 新增）。"""
    _table(kind)
    row = conn.execute(
        "SELECT * FROM record_signatures WHERE owner_type=? AND owner_id=?"
        " ORDER BY id DESC LIMIT 1", (kind, oid)).fetchone()
    if row is None or dict(row)["status"] != "signed":
        return {"ok": True, "signed": False, "match": None}
    d = dict(row)
    current = _content_hash(conn, kind, oid)
    match = current == d["content_hash"]
    if not match and kind == "sample":
        # 迁移把 samples.collection_id 清成 NULL 之前签的旧签名：
        # 旧哈希包含 collection_id；逐个集合值尝试，避免升级后旧签名全部变红。
        try:
            cids = [r[0] for r in conn.execute("SELECT id FROM collections")]
        except Exception:                       # noqa: BLE001
            cids = []
        for cid in cids + [None]:
            if _content_hash(conn, kind, oid, legacy_collection=cid) == d["content_hash"]:
                match = True
                break
            # 旧版样品签名还错误地包含同 id 反应的 _comps（甚至同时含 collection_id）。
            if _content_hash(conn, kind, oid, legacy_collection=cid,
                             legacy_comps=True) == d["content_hash"]:
                match = True
                break
    return {"ok": True, "signed": True, "match": match,
            "stored": d["content_hash"], "current": current}


@router.post("/password")
def change_sign_password(p: SignPasswordIn) -> dict:
    """设置/修改当前账户（或单用户模式）的归档密码。

    已存在密码（包括从旧版全局密码回退的）时必须先验证原密码；
    修改后只影响后续签名/解锁，既有签名的哈希不受影响。
    """
    scope = _scope()
    if config.sign_pw_from_env():
        raise HTTPException(400, "归档密码由环境变量 ELN_SIGN_PW 固定，无法在这里修改")
    if len(p.new or "") < config.SIGN_PW_MIN:
        raise HTTPException(400, f"归档密码至少 {config.SIGN_PW_MIN} 位")
    if config.sign_pw_hash(scope):
        if not config.verify_sign_pw(p.old, scope):
            raise HTTPException(401, "原归档密码错误")
    elif p.old:
        raise HTTPException(401, "原归档密码错误")
    config.set_sign_pw(p.new, scope)
    return {"ok": True, "pw_set": True}


@router.post("")
def sign(p: SignIn) -> dict:
    """签名并锁定记录（只读归档）。首次需设置归档密码。

    2026-12-19 审查修复：哈希计算、插入签名、设置锁定、存快照全部放进
    同一个 open_store() + transaction()，并持写锁计算哈希——不再存在
    「算完哈希到落库之间记录被改」以及「有签名没锁 / 有锁没签名」的中间态。
    """
    table = _table(p.kind)
    signer = _current_name()
    scope = _scope()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    # 先做纯参数校验（不改状态），避免事务里失败后留下已设置的密码
    if not config.sign_pw_hash(scope) and len(p.archive_pw) < config.SIGN_PW_MIN:
        raise HTTPException(400, f"首次签名请设置归档密码（至少 {config.SIGN_PW_MIN} 位），解锁时要用")
    with open_store() as (st, _):
        need_pw = False
        with st.transaction():
            exists = st.one(f"SELECT id FROM {table} WHERE id=?", (p.id,))
            if exists is None:
                raise HTTPException(404, "记录不存在")
            old = st.one(
                "SELECT status FROM record_signatures WHERE owner_type=? AND owner_id=?"
                " ORDER BY id DESC LIMIT 1", (p.kind, p.id))
            if old and old["status"] == "signed":
                raise HTTPException(409, "这条记录已签名，先解锁再重新签名")
            if not config.sign_pw_hash(scope):
                need_pw = True
            digest = _content_hash(st.conn, p.kind, p.id)
            st.run(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status,reason) VALUES(?,?,?,?,?,?,?)",
                (p.kind, p.id, signer, now, digest, "signed", p.note or ""))
            st.set_locked(p.kind, p.id, True)
            st.save_snapshot(p.kind, p.id, "sign")
        # 事务提交成功后再写 settings.json（仍在 open_store 写锁内，避免并发首签竞态）；
        # 若上面事务失败，不会出现「密码已落盘但没签成」的不一致状态。
        if need_pw:
            config.set_sign_pw(p.archive_pw, scope)
    notify("on_sign", {"kind": p.kind, "id": p.id, "signer": signer,
                       "hash": digest, "note": p.note})
    return {"ok": True, "signed": True, "signer": signer,
            "signed_at": now, "content_hash": digest}


@router.post("/unlock")
def unlock(p: UnsignIn) -> dict:
    """校验归档密码后解锁，允许重新编辑；旧签名标记失效。

    2026-12-19 审查修复：改签名状态与解除锁定放进同一事务；密码与状态
    都在写锁内校验，避免两次并发解锁/签名交叉产生不一致。
    """
    _table(p.kind)
    scope = _scope()
    by = _current_name()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with open_store() as (st, _):
        with st.transaction():
            row = st.one(
                "SELECT * FROM record_signatures WHERE owner_type=? AND owner_id=?"
                " ORDER BY id DESC LIMIT 1", (p.kind, p.id))
            if row is None or row["status"] != "signed":
                raise HTTPException(400, "这条记录未签名，无需解锁")
            if not config.sign_pw_hash(scope):
                raise HTTPException(400, "未设置归档密码，无法解锁")
            if not config.verify_sign_pw(p.password, scope):
                raise HTTPException(401, "归档密码错误")
            st.run(
                "UPDATE record_signatures SET status='unlocked', unlocked_by=?,"
                " unlocked_at=?, reason=? WHERE id=?",
                (by, now, p.reason or "", row["id"]))
            st.set_locked(p.kind, p.id, False)
    notify("on_unlock", {"kind": p.kind, "id": p.id,
                         "by": by, "reason": p.reason})
    return {"ok": True, "signed": False, "unlocked_by": by,
            "unlocked_at": now}
