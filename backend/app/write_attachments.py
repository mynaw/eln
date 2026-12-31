# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

import base64
import os
import re
import secrets
import tempfile
import time
from fastapi import File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from . import audit, auth
from .service import guard_unlocked, open_store
from .write_common import (Owner, _UPLOAD_AUTH_MAX, _UPLOAD_AUTH_TTL, _UPLOAD_AUTHS, _UPLOAD_LOCK, router)

_ATTACH_NAME_MAX = 255

# Windows 保留设备名（不区分大小写；带扩展名时也保留，如 CON.txt / NUL.pdf）。
_WIN_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_WIN_BAD_NAME_CHARS = set('<>:"/\\|?*')


def _safe_upload_name(raw: str) -> str:
    """把上传文件名归一为可安全落盘的 basename。

    旧逻辑只做 os.path.basename 就拼临时文件路径，CON/NUL/aux.txt/<>/\n 等
    Windows 保留名或非法字符会在写临时文件时抛 OSError 变成 500。这里在
    创建任何文件前先校验，非法名返回 400；路径分隔符仍按旧语义只保留尾段。
    """
    text = str(raw or "")
    name = text.replace("\\", "/").rstrip("/").split("/")[-1].strip()
    if not name:
        return "附件"
    if len(name) > _ATTACH_NAME_MAX:
        raise HTTPException(400, f"文件名过长（最多 {_ATTACH_NAME_MAX} 个字符）")
    if name in (".", "..") or not name.rstrip(". "):
        raise HTTPException(400, "文件名不合法")
    if any(ord(ch) < 32 or ord(ch) == 127 or ch in _WIN_BAD_NAME_CHARS
           for ch in name):
        raise HTTPException(
            400, "文件名包含非法字符（不能含控制字符或 < > : \" | ? *）")
    core = name.rstrip(" .")
    stem = core.split(".", 1)[0].strip().upper()
    if stem in _WIN_RESERVED_NAMES or re.fullmatch(r"(?:COM|LPT)[1-9¹²³]", stem):
        raise HTTPException(400, "文件名不能使用 Windows 保留设备名（如 CON/NUL/AUX）")
    return name


def _limits() -> tuple[int, int]:
    """从门面动态读取上限，保持 mock.patch.object(write_api, ...) 生效。"""
    from . import write_api
    return write_api.ATTACH_LIMIT_BYTES, write_api.ATTACH_HARD_LIMIT_BYTES


def _prune_upload_auths(now: float) -> None:
    """清掉过期授权；仍超上限时丢最早到期的一批（调用方持 _UPLOAD_LOCK）。"""
    for key, rec in list(_UPLOAD_AUTHS.items()):
        if rec["exp"] <= now:
            _UPLOAD_AUTHS.pop(key, None)
    if len(_UPLOAD_AUTHS) > _UPLOAD_AUTH_MAX:
        oldest = sorted(_UPLOAD_AUTHS.items(), key=lambda kv: kv[1]["exp"])
        for key, _ in oldest[: len(_UPLOAD_AUTHS) - _UPLOAD_AUTH_MAX]:
            _UPLOAD_AUTHS.pop(key, None)


class AttachIn(BaseModel):
    owner_type: Owner
    owner_id: int
    name: str = Field(max_length=_ATTACH_NAME_MAX)
    b64: str
    kind: str | None = None
    auth_token: str | None = None      # >64MB 上传时的一次性授权 token


class AttachAuthorizeIn(BaseModel):
    owner_type: Owner
    owner_id: int
    name: str = Field(max_length=_ATTACH_NAME_MAX)
    size: int


def _check_owner(st, owner_type: str, owner_id: int) -> None:
    """校验附件归属记录存在且未锁定/未签名；否则 404 / 423。"""
    if owner_type not in ("sample", "reaction"):
        raise HTTPException(400, "归属类型只能是 sample / reaction")
    table = "samples" if owner_type == "sample" else "reactions"
    if st.one(f"SELECT id FROM {table} WHERE id=?", (owner_id,)) is None:
        raise HTTPException(404, "归属记录不存在")
    guard_unlocked(st, owner_type, owner_id)


@router.post("/attachments/authorize")
def authorize_attachment(p: AttachAuthorizeIn) -> dict:
    """为「超过 64MB 的单次附件上传」签发一次性授权。

    授权绑定 用户 + owner + 文件名 + 字节数，120 秒内有效、用一次即作废；
    每次超限上传都需要重新申请（可重复请求）。
    """
    if p.size <= _limits()[0]:
        raise HTTPException(400, "文件未超过 64 MB，无需授权")
    if p.size > _limits()[1]:
        raise HTTPException(
            413, f"单个附件硬上限 {_limits()[1] // (1024 * 1024)} MB")
    if not (p.name or "").strip():
        raise HTTPException(400, "缺少文件名")
    name = _safe_upload_name(p.name)
    me = auth.current()
    with open_store() as (st, _):
        _check_owner(st, p.owner_type, p.owner_id)
    if me:
        blocker = auth.quota_blocker(me["id"], p.size / (1024 * 1024))
        if blocker:
            raise HTTPException(413, blocker)
    token = secrets.token_urlsafe(24)
    now = time.time()
    rec = {"exp": now + _UPLOAD_AUTH_TTL, "uid": (me or {}).get("id") or "",
           "owner_type": p.owner_type, "owner_id": int(p.owner_id),
           "name": name, "size": int(p.size)}
    with _UPLOAD_LOCK:
        _prune_upload_auths(now)
        _UPLOAD_AUTHS[token] = rec
    return {"ok": True, "token": token, "expires_in": int(_UPLOAD_AUTH_TTL)}


def upload_token_live(token: str) -> bool:
    """token 是否存在、未过期且未被其他上传占用（供中间件前置检查）。"""
    token = (token or "").strip()
    if not token:
        return False
    now = time.time()
    with _UPLOAD_LOCK:
        _prune_upload_auths(now)
        rec = _UPLOAD_AUTHS.get(token)
        return bool(rec and rec["exp"] > now and not rec.get("in_use"))


def _claim_upload_auth(token: str, owner_type: str, owner_id: int,
                       name: str, size: int) -> None:
    """校验并把一次性上传授权标记为「使用中」（绑定用户/归属/文件名/大小）。"""
    token = (token or "").strip()
    if not token:
        raise HTTPException(413, "单个附件超过 64 MB，需要先确认本次上传授权")
    me = auth.current()
    uid = (me or {}).get("id") or ""
    now = time.time()
    with _UPLOAD_LOCK:
        _prune_upload_auths(now)
        rec = _UPLOAD_AUTHS.get(token)
        ok = (rec is not None and rec["exp"] > now and not rec.get("in_use")
              and rec["uid"] == uid
              and rec["owner_type"] == owner_type
              and rec["owner_id"] == int(owner_id)
              and rec["name"] == name and rec["size"] == int(size))
        if not ok:
            raise HTTPException(413, "上传授权无效/已过期或与本次文件不匹配，请重新授权")
        rec["in_use"] = True


def _finish_upload_auth(token: str, success: bool) -> None:
    """上传结束时结算：成功则作废 token；失败则释放占位，允许同 token 重试。"""
    token = (token or "").strip()
    if not token:
        return
    with _UPLOAD_LOCK:
        if success:
            _UPLOAD_AUTHS.pop(token, None)
        else:
            rec = _UPLOAD_AUTHS.get(token)
            if rec is not None:
                rec.pop("in_use", None)


def _guess_kind(name: str) -> str:
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    kind = {"pdf": "PDF", "png": "图片", "jpg": "图片", "jpeg": "图片",
            "webp": "图片", "xlsx": "表格", "csv": "表格", "docx": "文档"}.get(ext)
    if kind:
        if any(k in name.lower() for k in ("nmr", "fid", "1h", "13c")):
            return "NMR"
        return kind
    if any(k in name.lower() for k in ("nmr", "fid", "1h", "13c")):
        return "NMR"
    return ext.upper() or "文件"


@router.post("/attachments")
def upload_attachment(p: AttachIn) -> dict:
    raw = p.b64.strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        blob = base64.b64decode(raw)
    except Exception:                       # noqa: BLE001
        raise HTTPException(400, "base64 解码失败")
    if not blob:
        raise HTTPException(400, "文件是空的")
    # 旧 base64 JSON 接口只接受 ≤64MB；大文件必须走流式 multipart 接口，
    # 避免把 64~512MB 文件整体编码/解码/序列化进内存。
    if len(blob) > _limits()[0]:
        raise HTTPException(
            413, "base64 上传接口仅支持 64 MB 及以下；大文件请改用流式上传接口 "
                 "/api/attachments/stream（>64 MB 需先申请上传授权）")

    # 账户模式下按管理员分配的配额挡一下；这里只做快速失败，最终复核必须在
    # open_store() 写锁内执行（见下），避免并发上传同时通过预检。
    me = auth.current()
    if me:
        # 2026-12-19：把本次上传大小算进配额，临界账号不能一次顶爆
        blocker = auth.quota_blocker(me["id"], len(blob) / (1024 * 1024))
        if blocker:
            raise HTTPException(413, blocker)
    name = _safe_upload_name(p.name)
    kind = p.kind or _guess_kind(name)
    tmpdir = tempfile.mkdtemp(prefix="eln2-up-")
    src = os.path.join(tmpdir, name)
    try:
        with open(src, "wb") as fh:
            fh.write(blob)
        with open_store() as (st, _):
            _check_owner(st, p.owner_type, p.owner_id)
            if me:
                # 写锁内按本次实际字节数原子复核，串行化并发上传后再落盘。
                blocker = auth.quota_blocker(me["id"], len(blob) / (1024 * 1024))
                if blocker:
                    raise HTTPException(413, blocker)
            with st.transaction():
                st.save_snapshot(p.owner_type, p.owner_id, "save")
                aid = st.import_attachment(p.owner_type, p.owner_id, src, kind, title=name)
                audit.append(st.conn, "create", "attachment", aid, f"上传附件 {name}",
                             after={"owner_type": p.owner_type, "owner_id": p.owner_id,
                                    "kind": kind, "title": name})
    finally:
        import shutil

        shutil.rmtree(tmpdir, ignore_errors=True)
    auth.invalidate_usage_cache(auth.current() and auth.current()["id"])
    return {"ok": True, "id": aid, "kind": kind}


def _import_streamed_attachment(src: str, owner_type: str, owner_id: int,
                               kind: str, name: str, size_bytes: int = 0) -> int:
    """同步 DB 入库：从 async 路由通过 run_in_threadpool 调用，避免阻塞事件循环。"""
    with open_store() as (st, _):
        me = auth.current()
        if me:
            # 最终配额检查与文件入库在同一把写锁内，按实际写入大小复核；
            # 并发请求只有前一个释放写锁后，后一个才看到新增占用。
            blocker = auth.quota_blocker(
                me["id"], max(0, int(size_bytes)) / (1024 * 1024))
            if blocker:
                raise HTTPException(413, blocker)
        _check_owner(st, owner_type, owner_id)
        with st.transaction():
            st.save_snapshot(owner_type, owner_id, "save")
            aid = st.import_attachment(owner_type, owner_id, src, kind, title=name)
            audit.append(st.conn, "create", "attachment", aid, f"上传附件 {name}",
                         after={"owner_type": owner_type, "owner_id": owner_id,
                                "kind": kind, "title": name})
            return aid


@router.post("/attachments/stream")
async def upload_attachment_stream(
    owner_type: str = Form(...),
    owner_id: int = Form(...),
    name: str = Form(...),
    kind: str | None = Form(None),
    auth_token: str | None = Form(None),
    upload_token_header: str | None = Header(None, alias="X-ELN-Upload-Token"),
    file: UploadFile = File(...),
) -> dict:
    """大文件流式上传（multipart/form-data），边读边写临时文件，不整体进内存。

    >64MB 时需带一次性授权 auth_token（Form 字段或 X-ELN-Upload-Token 头均可）；
    按 Content-Length + 实际写入字节数双重限制，超过硬上限立即中断。
    小文件也可走这里（≤64MB 免授权）。
    """
    name = _safe_upload_name(name)
    # multipart 表单参数不像 JSON 模型那样有 Literal 校验，必须在写临时文件前拒绝。
    if owner_type not in ("sample", "reaction"):
        raise HTTPException(400, "归属类型只能是 sample / reaction")
    token = (upload_token_header or auth_token or "").strip()
    clen = file.size if isinstance(file.size, int) else 0
    if clen > _limits()[1]:
        raise HTTPException(
            413, f"单个附件硬上限 {_limits()[1] // (1024 * 1024)} MB")

    me = auth.current()
    if me and clen > 0:
        blocker = auth.quota_blocker(me["id"], clen / (1024 * 1024))
        if blocker:
            raise HTTPException(413, blocker)

    tmpdir = tempfile.mkdtemp(prefix="eln2-stream-")
    src = os.path.join(tmpdir, name)
    written = 0
    claimed = False
    try:
        with open(src, "wb") as fh:
            while True:
                chunk = await file.read(1024 * 1024)       # 每次 1MB
                if not chunk:
                    break
                written += len(chunk)
                if written > _limits()[1]:
                    raise HTTPException(
                        413, f"单个附件硬上限 "
                             f"{_limits()[1] // (1024 * 1024)} MB")
                fh.write(chunk)
        if written == 0:
            raise HTTPException(400, "文件是空的")
        # 实际上传大小确定后再检查一次配额（防止 file.size 缺失/不准确时绕过）
        me = auth.current()
        if me:
            blocker = auth.quota_blocker(me["id"], written / (1024 * 1024))
            if blocker:
                raise HTTPException(413, blocker)
        if written > _limits()[0]:
            _claim_upload_auth(token, owner_type, owner_id, name, written)
            claimed = True
        kind = kind or _guess_kind(name)
        aid = await run_in_threadpool(
            _import_streamed_attachment, src, owner_type, owner_id, kind, name, written)
        if claimed:
            _finish_upload_auth(token, True)
    except Exception:
        if claimed:
            _finish_upload_auth(token, False)
        raise
    finally:
        import shutil

        shutil.rmtree(tmpdir, ignore_errors=True)
    auth.invalidate_usage_cache(auth.current() and auth.current()["id"])
    return {"ok": True, "id": aid, "kind": kind}


@router.delete("/attachments/{aid}")
def remove_attachment(aid: int) -> dict:
    with open_store() as (st, _):
        row = st.one("SELECT * FROM attachments WHERE id=?", (aid,))
        if row is None:
            return {"ok": True}
        guard_unlocked(st, row["owner_type"], row["owner_id"])
        with st.transaction():
            st.save_snapshot(row["owner_type"], row["owner_id"], "save")
            old = dict(row)
            st.delete_attachment(aid)
            audit.append(st.conn, "delete", "attachment", aid,
                         f"移除附件登记 {old.get('title') or old.get('path') or aid}",
                         before={"owner_type": old.get("owner_type"),
                                 "owner_id": old.get("owner_id"),
                                 "title": old.get("title"), "path": old.get("path")})
    auth.invalidate_usage_cache(auth.current() and auth.current()["id"])
    return {"ok": True}


class OrphanCleanupIn(BaseModel):
    paths: list[str] = []


@router.get("/attachments/orphans")
def list_orphan_attachments() -> dict:
    """扫描当前账户 attachments/ 下没有登记的文件（只读，不删除）。"""
    with open_store(write=False) as (st, _):
        paths = st.orphan_attachment_files()
        items = []
        total = 0
        for p in paths:
            try:
                size = os.path.getsize(p)
            except OSError:
                size = 0
            total += size
            items.append({"path": p, "name": os.path.basename(p), "size": size})
    return {"ok": True, "items": items, "count": len(items), "total_bytes": total}


@router.post("/attachments/orphans/cleanup")
def cleanup_orphan_attachments(p: OrphanCleanupIn) -> dict:
    """删除扫描到的未登记附件。只清理仍在 attachments/ 内且确实未登记的路径。"""
    want = [x for x in (p.paths or []) if x]
    if not want:
        return {"ok": True, "removed": 0, "freed_bytes": 0}
    with open_store() as (st, _):
        # 路径范围/是否已登记/实际大小/删除统一在 Store 内校验；不得在
        # 校验之前对用户输入调用 os.path.getsize（UNC 会触发 SMB 外联）。
        removed, freed = st.purge_orphan_files_with_size(want)
    auth.invalidate_usage_cache(auth.current() and auth.current()["id"])
    return {"ok": True, "removed": removed, "freed_bytes": freed}


# ---------------------------------------------------------------- 笔记块
