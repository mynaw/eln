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
import base64
import json
import os
from datetime import datetime
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import audit, auth, config
from .service import AttemptLimiter, src_import
from .api import get_conn, rows
from .service import open_store, record_collection_locked

router = APIRouter(prefix="/api/sign")
_SIGN_PW_LIMIT = AttemptLimiter(max_attempts=5, window=60.0)
_UNLOCK_LIMIT = AttemptLimiter(max_attempts=5, window=60.0)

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

# 2026-12-29 之前的 v1 哈希把这些后来新增的分类/安全/ORD/ICH 元数据整体剔除，
# 以免加列就让旧签名失效。v2（当前默认）把它们全部纳入内容哈希；校验旧签名时
# 用 legacy_metadata=True 按 v1 字段集合复算，所以旧签名仍可验证、不会变红。
_LEGACY_METADATA_DROP = {
    "ghs_signal", "ghs_codes", "hazard_list_no", "category_code", "inchikey",
    "setup", "workups", "outcomes", "reaction_type_class", "reaction_type",
    "ich_solvent_class", "gmp_starting_material", "name_en",
}
_LEGACY_COMP_DROP = {"functions", "is_desired_product", "impurity_class"}


def _strip_volatile(row: dict, drop: set[str]) -> dict:
    return {k: v for k, v in row.items() if k not in drop}


_LEGACY_UNSET = object()


def _content_hash(conn, kind: str, oid: int, legacy_collection=_LEGACY_UNSET,
                  legacy_comps: bool = False, legacy_metadata: bool = False,
                  legacy_name_en: bool = False) -> str:
    """把记录主体 + 组成 + 绘制 + 块（剔除运行时字段）拼成稳定 JSON，算 sha256。

    反应的内容包含自身组分；药剂没有反应组分。
    历史版本曾错误地把同 id 的 reaction_components 混进样品哈希，校验旧签名时
    通过 legacy_comps=True 复算旧格式，避免升级后已有样品签名全部变红。
    legacy_metadata=True 复算 2026-12-29 之前的 v1 哈希（不含分类/安全/ORD/ICH
    字段）；默认的 v2 哈希包含全部内容字段，新签名能发现对这些字段的改写。
    legacy_name_en=True 复算「双库改造前签下的 v2 样品」：当时 samples 还没有
    name_en 列，哈希里没有这个键；仅在当前 name_en 为空时用于旧签名兼容。
    """
    table = "samples" if kind == "sample" else "reactions"
    rec = conn.execute(f"SELECT * FROM {table} WHERE id=?", (oid,)).fetchone()
    if rec is None:
        raise HTTPException(404, "记录不存在")
    _drop = _VOLATILE_RECORD
    if legacy_metadata:
        _drop = _drop | _LEGACY_METADATA_DROP
    if legacy_name_en and kind == "sample":
        _drop = _drop | {"name_en"}
    data = _strip_volatile(dict(rec), _drop)
    if kind == "sample":
        # 2026-12-30：药剂已分库，但旧签名哈希不含 collection_id，
        # 保留这一剔除以兼容历史签名；反应仍保留 collection_id。
        data.pop("collection_id", None)
        if legacy_collection is not _LEGACY_UNSET:
            # 兼容升级前签下的旧样品签名（旧哈希包含 collection_id）。
            data["collection_id"] = legacy_collection
    if kind == "reaction" or legacy_comps:
        # v1 把 functions / is_desired_product / impurity_class 当元数据剔除；v2 纳入
        comp_drop = _LEGACY_COMP_DROP if legacy_metadata else set()
        data["_comps"] = [_strip_volatile(dict(r), comp_drop)
                          for r in rows(conn.execute(
            "SELECT * FROM reaction_components WHERE reaction_id=? ORDER BY id", (oid,)))]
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
    meaning: str = "作者"      # 签名含义：作者 / 复核 / 批准（21 CFR Part 11）
    tsa_url: str | None = None  # 可选 RFC 3161 TSA 服务地址；也支持 ELN_TSA_URL


class UnsignIn(BaseModel):
    kind: str
    id: int
    password: str
    reason: str | None = None


class SignPasswordIn(BaseModel):
    old: str = ""
    new: str


# ---------------------------------------------------------------- 接口
def _tsa_verified(token_b64: str | None, digest: str | None) -> bool:
    """重新校验已存 TSA token（不能只凭 token 非空就报“已验证”）。"""
    if not token_b64 or not digest:
        return False
    try:
        return bool(src_import("rfc3161").verify_timestamp(
            base64.b64decode(token_b64), digest).get("ok"))
    except Exception:                           # noqa: BLE001
        return False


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
    tsa_ok = _tsa_verified(d.get("tsa_token"), d.get("content_hash"))
    return {"ok": True, "signed": d["status"] == "signed", "pw_set": pw_set,
            "signer": d["signer"], "signed_at": d["signed_at"],
            "content_hash": d["content_hash"], "status": d["status"],
            "unlocked_by": d["unlocked_by"], "unlocked_at": d["unlocked_at"],
            "reason": d["reason"],
            "meaning": d.get("meaning") or "作者",
            "tsa_url": d.get("tsa_url"), "tsa_gen_time": d.get("tsa_gen_time"),
            "tsa_verified": tsa_ok,
            "signature_mode": "rfc3161" if tsa_ok else "local"}


def _matches_stored_hash(conn, kind: str, oid: int, stored: str,
                         legacy_metadata: bool, legacy_name_en: bool = False) -> bool:
    """按给定字段方案（v1/v2）比对签名哈希，含样品的历史格式兼容。"""
    def _match(**kw) -> bool:
        return _content_hash(conn, kind, oid, legacy_metadata=legacy_metadata,
                             legacy_name_en=legacy_name_en, **kw) == stored

    if _match():
        return True
    if kind == "sample":
        # 迁移把 samples.collection_id 清成 NULL 之前签的旧签名：
        # 旧哈希包含 collection_id；逐个集合值尝试，避免升级后旧签名全部变红。
        try:
            cids = [r[0] for r in conn.execute("SELECT id FROM collections")]
        except Exception:                       # noqa: BLE001
            cids = []
        for cid in cids + [None]:
            if _match(legacy_collection=cid):
                return True
            # 旧版样品签名还错误地包含同 id 反应的 _comps（甚至同时含 collection_id）。
            if _match(legacy_collection=cid, legacy_comps=True):
                return True
    return False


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
    stored = d["content_hash"]
    current = _content_hash(conn, kind, oid)
    match = current == stored
    scheme = "v2" if match else None
    if not match:
        # 2026-12-30 双库改造给 samples 新增 name_en 列。升级前用 v2 签的
        # 样品没有这个键，迁移后 SELECT * 多出 name_en=NULL 会让旧签名全
        # 部变红。仅当当前 name_en 为空时尝试「剔除 name_en 的 v2」，
        # 避免把升级后对 name_en 的篡改误判成有效。
        name_en_empty = False
        if kind == "sample":
            rec = conn.execute("SELECT name_en FROM samples WHERE id=?", (oid,)).fetchone()
            name_en_empty = rec is None or not str(rec["name_en"] or "").strip()
        if (kind == "sample" and name_en_empty
                and _matches_stored_hash(conn, kind, oid, stored,
                                         legacy_metadata=False, legacy_name_en=True)):
            match = True
            scheme = "legacy-v2"
        # 旧签名按 v1 字段集合复算：新增字段当时还没纳入哈希，旧签名仍然有效。
        # 新签名存的是 v2 哈希，改任何一个新增字段都会 match=False。
        elif _matches_stored_hash(conn, kind, oid, stored, legacy_metadata=True):
            match = True
            scheme = "legacy-v1"
    return {"ok": True, "signed": True, "match": match,
            "stored": stored, "current": current, "hash_scheme": scheme}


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
        key = f"sign-pw|{scope or 'local'}"
        wait = _SIGN_PW_LIMIT.guard(key)
        if wait:
            raise HTTPException(429, f"密码尝试次数过多，请 {wait} 秒后再试")
        if not config.verify_sign_pw(p.old, scope):
            raise HTTPException(401, "原归档密码错误")
        _SIGN_PW_LIMIT.clear(key)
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
    if p.meaning not in ("作者", "复核", "批准"):
        raise HTTPException(400, "签名含义只能是「作者」「复核」「批准」")
    table = _table(p.kind)
    signer = _current_name()
    scope = _scope()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    # 先做纯参数校验（不改状态），避免事务里失败后留下已设置的密码
    if not config.sign_pw_hash(scope) and len(p.archive_pw) < config.SIGN_PW_MIN:
        raise HTTPException(400, f"首次签名请设置归档密码（至少 {config.SIGN_PW_MIN} 位），解锁时要用")
    tsa_url = (p.tsa_url or os.environ.get("ELN_TSA_URL") or "").strip() or None
    tsa_token = None
    tsa_gen_time = None
    tsa_note = ""
    tsa_digest = None
    if tsa_url:
        rfc = src_import("rfc3161")
        ok_url, why = rfc.validate_tsa_url(tsa_url)
        if not ok_url:
            raise HTTPException(400, "TSA 地址不允许：" + why)
        # 网络请求不能放在写锁/事务里：先只读核对记录、取当前哈希；
        # 真正落库时再次计算哈希并比对，期间被改则 409 要求重试。
        with open_store(write=False) as (st_ro, _):
            if st_ro.one(f"SELECT id FROM {table} WHERE id=?", (p.id,)) is None:
                raise HTTPException(404, "记录不存在")
            old_ro = st_ro.one(
                "SELECT status FROM record_signatures WHERE owner_type=? AND owner_id=?"
                " ORDER BY id DESC LIMIT 1", (p.kind, p.id))
            if old_ro and old_ro["status"] == "signed":
                raise HTTPException(409, "这条记录已签名，先解锁再重新签名")
            tsa_digest = _content_hash(st_ro.conn, p.kind, p.id)
        got = rfc.request_timestamp(tsa_url, tsa_digest)
        if got.get("ok"):
            tsa_token, tsa_gen_time = got["token_b64"], got["gen_time"]
        else:
            tsa_note = "；TSA 时间戳失败：" + got.get("message", "")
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
            if tsa_token is not None and digest != tsa_digest:
                raise HTTPException(409, "签名过程中记录被修改，请重新发起签名"
                                         "（原 TSA 时间戳未绑定先前的哈希）")
            st.run(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status,reason,meaning,tsa_token,tsa_url,tsa_gen_time) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (p.kind, p.id, signer, now, digest, "signed", p.note or "",
                 p.meaning, tsa_token, tsa_url, tsa_gen_time))
            st.set_locked(p.kind, p.id, True)
            st.save_snapshot(p.kind, p.id, "sign")
            audit.append(st.conn, "sign", p.kind, p.id,
                         f"{p.meaning}签名：{signer}（{'RFC3161 时间戳' if tsa_token else '本地时间戳'}）"
                         + tsa_note,
                         after={"meaning": p.meaning, "signer": signer,
                                "content_hash": digest, "tsa": tsa_url or "local"})
        # 事务提交成功后再写 settings.json（仍在 open_store 写锁内，避免并发首签竞态）；
        # 若上面事务失败，不会出现「密码已落盘但没签成」的不一致状态。
        if need_pw:
            config.set_sign_pw(p.archive_pw, scope)
    notify("on_sign", {"kind": p.kind, "id": p.id, "signer": signer,
                       "hash": digest, "note": p.note})
    return {"ok": True, "signed": True, "signer": signer,
            "signed_at": now, "content_hash": digest, "meaning": p.meaning,
            "signature_mode": "rfc3161" if tsa_token else "local",
            "tsa_gen_time": tsa_gen_time, "tsa_note": tsa_note}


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
            if record_collection_locked(st, p.kind, p.id):
                raise HTTPException(423, "该库已锁定，请先在侧栏解锁本库再解锁记录")
            if not config.sign_pw_hash(scope):
                raise HTTPException(400, "未设置归档密码，无法解锁")
            key = f"sign-unlock|{scope or 'local'}|{p.kind}:{p.id}"
            wait = _UNLOCK_LIMIT.guard(key)
            if wait:
                raise HTTPException(429, f"密码尝试次数过多，请 {wait} 秒后再试")
            if not config.verify_sign_pw(p.password, scope):
                raise HTTPException(401, "归档密码错误")
            _UNLOCK_LIMIT.clear(key)
            st.run(
                "UPDATE record_signatures SET status='unlocked', unlocked_by=?,"
                " unlocked_at=?, reason=? WHERE id=?",
                (by, now, p.reason or "", row["id"]))
            st.set_locked(p.kind, p.id, False)
            audit.append(st.conn, "unlock", p.kind, p.id,
                         f"解锁签名：{by}（原签名人 {row['signer']}）",
                         before={"signer": row["signer"], "meaning": row["meaning"] if "meaning" in row.keys() else "作者"},
                         after={"unlocked_by": by, "reason": p.reason})
    notify("on_unlock", {"kind": p.kind, "id": p.id,
                         "by": by, "reason": p.reason})
    return {"ok": True, "signed": False, "unlocked_by": by,
            "unlocked_at": now}
