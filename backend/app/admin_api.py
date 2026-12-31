# -*- coding: utf-8 -*-
"""管理员接口：账户增删改、配额、账户模式开关。

权限：/api/admin/* 在账户模式下必须登录且是管理员；单用户模式（未开账户）下
只开放 auth-mode，用来「开启账户模式」——那时本来就没有登录概念。

几个刻意的约束：
* 最后一个管理员不能删、不能降级，避免把自己锁在门外。
* 删账号不删数据目录（里面是实验记录），接口会把目录路径回给前端提示。
* 关掉账户模式只是不再拦截登录，各账户的数据目录原地保留、随时能再开。
"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import auth
from .config import auth_from_env, auth_on
from .service import open_store

router = APIRouter(prefix="/api/admin")


def _me(request: Request) -> dict | None:
    return auth.session_user(request.cookies.get(auth.COOKIE))


def _require_admin(request: Request) -> dict:
    me = _me(request)
    if auth_on() and me is None:
        raise HTTPException(401, "未登录")
    if not auth.is_admin(me):
        raise HTTPException(403, "只有管理员能做这个操作")
    return me


class NewUser(BaseModel):
    name: str
    password: str
    quota_mb: int = 0


class UserPatch(BaseModel):
    name: str | None = None
    password: str | None = None
    quota_mb: int | None = None
    role: str | None = None


class AuthModeIn(BaseModel):
    enabled: bool
    name: str | None = None
    password: str | None = None


@router.get("/overview")
def overview(request: Request) -> dict:
    _require_admin(request)
    return auth.overview()


@router.post("/users")
def create_user(p: NewUser, request: Request) -> dict:
    _require_admin(request)
    try:
        user = auth.create_user(p.name, p.password, role=auth.ROLE_USER,
                                quota_mb=p.quota_mb)
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "user": user}


@router.patch("/users/{uid}")
def patch_user(uid: str, p: UserPatch, request: Request) -> dict:
    me = _require_admin(request)
    user = auth.get_user(uid)
    if user is None:
        raise HTTPException(404, "账户不存在")
    try:
        # 2026-12-19：一次改多项（改名+改密+配额+角色）全部校验后一次保存，失败不留半改状态
        change_name = (p.name.strip()
                       if p.name is not None and p.name.strip() and p.name.strip() != user["name"]
                       else None)
        change_role = (p.role if p.role is not None and p.role != user["role"] else None)
        user = auth.update_user(
            uid, name=change_name, password=p.password or None,
            quota_mb=p.quota_mb, role=change_role)
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc))
    # 改了自己的密码 → 旧会话已失效，前端要提示重新登录
    return {"ok": True, "user": user, "relogin": bool(p.password and uid == me["id"])}


@router.delete("/users/{uid}")
def delete_user(uid: str, request: Request) -> dict:
    me = _require_admin(request)
    if uid == me["id"]:
        raise HTTPException(400, "不能删除当前登录的管理员")
    try:
        return auth.delete_user(uid)
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc))


@router.get("/orphan-attachments")
def orphan_attachments(request: Request) -> dict:
    """扫描 attachments/ 里没有登记记录的孤儿文件（删除记录时物理文件刻意保留）。

    只读，返回路径 + 大小 + 合计；管理员确认后调 /api/admin/orphan-attachments/cleanup 删除。
    """
    _require_admin(request)
    with open_store() as (st, _):
        paths = st.orphan_attachment_files()
        items = []
        total = 0
        for p in paths:
            try:
                size = os.path.getsize(p)
            except OSError:
                size = 0
            total += size
            items.append({"path": p, "size": size})
    return {"ok": True, "count": len(items), "total_mb": round(total / (1024 * 1024), 2),
            "items": items}


class OrphanCleanupIn(BaseModel):
    paths: list[str] = []


@router.post("/orphan-attachments/cleanup")
def cleanup_orphan_attachments(p: OrphanCleanupIn, request: Request) -> dict:
    """删除指定的孤儿附件文件（只删 attachments/ 内、当前仍未登记的文件，双保险）。"""
    _require_admin(request)
    if not p.paths:
        return {"ok": True, "removed": 0}
    if len(p.paths) > 1000:
        raise HTTPException(400, "一次最多清理 1000 个文件")
    with open_store() as (st, _):
        removed = st.purge_orphan_files(p.paths)
    return {"ok": True, "removed": removed}


@router.post("/auth-mode")
def set_auth_mode(p: AuthModeIn, request: Request) -> dict:
    """开关账户模式。开启时若还没有管理员，必须同时给出名称与密码。"""
    if auth_from_env():
        raise HTTPException(
            400, "账户模式已被环境变量 ELN_AUTH 固定，请先去掉环境变量再从这里切换")

    if p.enabled:
        # 账户模式已经开启时，任何变更都必须由管理员发起（含重复提交 enabled=true）。
        if auth_on():
            _require_admin(request)
        if auth.admin_record() is None:
            if not (p.name and p.password):
                raise HTTPException(400, "开启账户模式需要先创建管理员：填名称与密码")
            try:
                user = auth.enable_auth(p.name, p.password)
            except auth.AuthError as exc:
                raise HTTPException(400, str(exc))
            return {"ok": True, "enabled": True, "admin": user}
        auth.enable_auth("", "")
        return {"ok": True, "enabled": True}

    # 关闭：必须是已登录的管理员
    _require_admin(request)
    auth.disable_auth()
    # 2026-12-18 审查修复：关闭账户模式后必须停掉网页服务，否则局域网会变成无鉴权开放服务
    try:
        from . import webapi as _webapi
        _webapi.stop_server()
    except Exception:                       # noqa: BLE001 —— 停服失败不影响关账户，但要留痕
        from .logging_setup import logger
        logger().exception("关闭账户模式后停止网页服务失败（请手动关闭网页服务）")
    return {"ok": True, "enabled": False}
