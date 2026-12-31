# -*- coding: utf-8 -*-
"""账户模式：登录校验 + 角色（管理员/子账号）+ 每人独立数据库目录。

模型与 22_ELN 保持一致（2026-11-17 定的那套）：

* **管理员**：第一个创建的账户。可以建/删子账号、重置密码、分配硬盘配额；
  自己不能被删（至少留一个管理员）。管理员密码另存一份**机器绑定加密**的
  可解密副本到 `data/recovery/<uid>.txt`，仅本机可找回（对齐 22_ELN）。
* **子账号**：只存不可逆哈希（PBKDF2-HMAC-SHA256 + 随机盐），
  密码丢了只能由管理员重置，找不回来。
* **每人一套库**：首个管理员沿用 `data/eln.db`，子账号 `data/users/<id>/`，
  互不可见。这是使用层面的隔离，不是加密数据库。
* **会话**：登录一次免登录 15 天，token 持久化到 `data/sessions.json`
  （机器绑定加密），重启程序不用重登。
* 账户模式开关存在 `data/settings.json`，在「设置 → 账户」里切。
"""
from __future__ import annotations

import base64
import contextvars
import copy
import functools
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .auth_crypto import (DPAPI_UI_FORBIDDEN, SALT, _fernet_key, _hash,
                          _machine_guid, protect, unprotect)
from .auth_session import (SESSIONS_FILE, _AUTH_LOCK, _load_sessions, _save_sessions,
                           _sessions)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="minutes")


_accounts_cache: dict = {"sig": None, "data": {"users": []}, "migrated": False}

from .config import DATA_DIR, DB as LEGACY_DB, auth_on, set_auth_on

_log = logging.getLogger(__name__)

ACCOUNTS = DATA_DIR / "accounts.json"
USERS_DIR = DATA_DIR / "users"
RECOVERY_DIR = DATA_DIR / "recovery"        # 管理员找回副本（单独文件夹）
SESSIONS_FILE = DATA_DIR / "sessions.json"  # 持久化会话（机器绑定加密）
SESSION_DAYS = 15
COOKIE = "eln_sid"
SALT = b"eln2-local-auth-v1"
DPAPI_UI_FORBIDDEN = 0x01       # 当前 Windows 用户级 DPAPI（同机其他用户解不开）

ROLE_ADMIN = "admin"
ROLE_USER = "user"
MIN_PASSWORD = 8
MIN_NAME = 2
MAX_QUOTA = 1_000_000                 # MB，够大了，再大就当没限制

# token → {uid, exp}：与 auth_session 共用同一个 dict（模块加载时已从磁盘恢复）
# _AUTH_LOCK 来自 auth_session（与会话模块共享同一把锁）


@contextmanager
def auth_lock():
    """公开的账户锁：管理员一次改多项（改名+改密+配额）时包住整段操作。"""
    with _AUTH_LOCK:
        yield


def locked(fn):
    """账户写操作装饰器：读 accounts.json → 修改 → 写回 全程持锁，避免丢更新。"""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _AUTH_LOCK:
            return fn(*args, **kwargs)
    return wrapper

# 当前请求的登录用户；中间件设置，写接口用它做配额检查
_CURRENT: contextvars.ContextVar = contextvars.ContextVar("eln_user", default=None)


def set_current(user: dict | None):
    return _CURRENT.set(user)


def reset_current(token) -> None:
    _CURRENT.reset(token)


def current() -> dict | None:
    return _CURRENT.get()


class AuthError(ValueError):
    """带用户可读消息的账户错误（接口直接返回 400）。"""


class AuthConflict(AuthError):
    """状态冲突（例如并发创建首个管理员时已被其他请求创建）。"""


# ---------------------------------------------------------------- 本机密文
# 2026-12-19 审查修复：找回副本与持久化会话改用「当前 Windows 用户级 DPAPI」
# （不再用机器级，同机其他 Windows 用户也解不开）；DPAPI 不可用时退回 Fernet
# （密钥由本机 MachineGuid 派生）。两种方式都只在本机本用户可用，不存明文。


def _write_recover(uid: str, password: str) -> None:
    """管理员密码的可解密副本写到单独文件夹，仅本机可找回。子账号不写。"""
    RECOVERY_DIR.mkdir(parents=True, exist_ok=True)
    f = RECOVERY_DIR / f"{uid}.txt"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(protect(password.encode("utf-8")), "utf-8")
    tmp.replace(f)


def _drop_recover(uid: str) -> None:
    try:
        (RECOVERY_DIR / f"{uid}.txt").unlink()
    except OSError:
        pass


def recover_admin(name: str | None = None) -> dict[str, str]:
    """本机明文找回管理员密码；换机器 / 换 Windows 用户解不开则报错。"""
    with _AUTH_LOCK:
        users = [u for u in _load()["users"] if u.get("role") == ROLE_ADMIN]
        if name:
            users = [u for u in users if u["name"] == name]
            if not users:
                raise AuthError("没有这个管理员账户")
        out: dict[str, str] = {}
        for u in users:
            f = RECOVERY_DIR / f"{u['id']}.txt"
            if not f.is_file():
                continue
            try:
                out[u["name"]] = unprotect(f.read_text("utf-8").strip()).decode("utf-8")
            except AuthError:
                continue
        if not out:
            raise AuthError("本机没有可找回的管理员密码。\n"
                            "找回副本只在本机当前 Windows 用户下生成；"
                            "换机器 / 重装系统 / 换系统用户后无法解出明文。")
        return out


# ---------------------------------------------------------------- 会话持久化
# 登录一次免登录 15 天；token 映射加密存盘，重启程序自动恢复。


def _load() -> dict:
    with _AUTH_LOCK:
        return _load_unlocked()


def _load_unlocked() -> dict:
    try:
        st = ACCOUNTS.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        _accounts_cache.update(sig=None, data={"users": []}, migrated=False)
        return {"users": []}
    if _accounts_cache.get("sig") == sig and _accounts_cache["migrated"]:
        # 返回深拷贝：很多调用方会改 data["users"] 里的字段再 _save(data)，
        # 直接返回缓存对象会被就地改掉，导致缓存与实际文件不一致。
        return copy.deepcopy(_accounts_cache["data"])
    try:
        data = json.loads(ACCOUNTS.read_text("utf-8"))
    except (ValueError, OSError):
        return {"users": []}
    if not isinstance(data, dict) or not isinstance(data.get("users"), list):
        return {"users": []}
    migrated = _migrate(data)
    if migrated:
        try:
            _save(data)
        except OSError:
            pass
        else:
            st = ACCOUNTS.stat()
            sig = (st.st_mtime_ns, st.st_size)
    _accounts_cache.update(sig=sig, data=copy.deepcopy(data), migrated=True)
    return data


def _migrate(data: dict) -> bool:
    """老账户文件补 role / quota_mb / data_dir；第一个账户升为管理员并继承旧库。"""
    users = data["users"]
    changed = False
    for i, u in enumerate(users):
        if "role" not in u:
            u["role"] = ROLE_USER
            changed = True
        if "quota_mb" not in u:
            u["quota_mb"] = 0
            changed = True
        if "data_dir" not in u:
            # 对齐 22_ELN：首个账户 data_dir="" 沿用原来的库；
            # 历史版本里第一个管理员误建了 users/<id> 空库，这里纠正为继承旧库，
            # 让「开启账户后旧数据读不到」的问题在升级后自动修复。
            u["data_dir"] = "" if i == 0 else f"users/{u['id']}"
            changed = True
        u.setdefault("created", "")
    if users and not any(u.get("role") == ROLE_ADMIN for u in users):
        users[0]["role"] = ROLE_ADMIN
        changed = True
    return changed


def _save(data: dict) -> None:
    with _AUTH_LOCK:                  # 并发管理员操作不会互相覆盖
        ACCOUNTS.parent.mkdir(parents=True, exist_ok=True)
        tmp = ACCOUNTS.with_name(ACCOUNTS.name + f".{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(ACCOUNTS)             # 原子替换，别让并发读到半个文件
        _accounts_cache["sig"] = None     # 强制下次 _load 重读（不再依赖 mtime 同秒比较）


def _public(user: dict) -> dict:
    return {
        "id": user["id"],
        "name": user["name"],
        "role": user.get("role", ROLE_USER),
        "quota_mb": int(user.get("quota_mb") or 0),
        "created": user.get("created", ""),
        "data_dir": user.get("data_dir", ""),
    }


def _record(uid: str) -> dict | None:
    for u in _load()["users"]:
        if u["id"] == uid:
            return u
    return None


def user_dir(uid: str) -> Path:
    """账户的数据根。第一个账户 data_dir="" → 沿用原来的库所在目录。"""
    rec = _record(uid)
    rel = (rec or {}).get("data_dir", "")
    if rel == "":                       # 首个管理员：继承旧库
        return LEGACY_DB.parent
    if rel:                              # 显式相对路径（相对 DATA_DIR）
        return DATA_DIR / rel
    return USERS_DIR / uid              # 老账户没字段：按子账号处理


def user_db(uid: str) -> Path:
    """账户的库路径。第一个账户就是原来的 eln.db（旧数据全部可见）。"""
    rec = _record(uid)
    rel = (rec or {}).get("data_dir", "")
    if rel == "":
        return Path(LEGACY_DB)
    if rel:
        d = DATA_DIR / rel
        return d / "eln.db"
    return USERS_DIR / uid / "eln.db"


# ---------------------------------------------------------------- 查询

def list_users() -> list[dict]:
    return [_public(u) for u in _load()["users"]]


def get_user(uid: str) -> dict | None:
    for u in _load()["users"]:
        if u["id"] == uid:
            return _public(u)
    return None


def admin_record() -> dict | None:
    for u in _load()["users"]:
        if u.get("role") == ROLE_ADMIN:
            return _public(u)
    return None


def is_admin(user: dict | None) -> bool:
    return bool(user) and user.get("role") == ROLE_ADMIN


def has_users() -> bool:
    return bool(_load()["users"])


def usage_mb(uid: str) -> float:
    """该账户的计费占用（MB）：库文件 + attachments 目录实际占用 + exports。

    2026-12-19：结果按 (uid, 目录签名) 缓存——管理员面板对每个账户各跑一次
    rglob 很慢（附件多时上千文件同步遍历阻塞请求）。签名 = 目标目录树内
    「文件总数 + 最大 mtime_ns」，与求和在同一次 os.walk 里算好；新增/删除/修改
    文件都会改变该签名，从而自然失效。写文件接口顺手调 invalidate_usage_cache()。

    2026-12-27：配额按账户实际磁盘占用计（attachments 全目录，含删除登记后
    保留的孤儿文件；必须显式清理孤儿附件后才释放配额）。这样不会出现
    「删登记→重新上传」绕过配额、磁盘却持续增长的问题。
    """
    rec = _record(uid) or {}
    if rec.get("data_dir", "") == "":
        db = Path(os.environ.get("ELN_DB") or LEGACY_DB)
        base = db.parent
    else:
        base = user_dir(uid)
        db = base / "eln.db"

    total = 0
    fcount = 0
    latest = 0

    def add(path) -> None:
        nonlocal total, fcount, latest
        try:
            st = os.stat(path)
        except OSError:
            return
        total += st.st_size
        fcount += 1
        latest = max(latest, st.st_mtime_ns)

    # 库本体（不计 WAL/SHM：它们随 checkpoint 伸缩，计入会让配额抖动）
    add(db)
    # exports 是用户导出产物，全部计入
    exports = base / "exports"
    if exports.is_dir():
        for dirpath, _dirnames, filenames in os.walk(exports):
            for fn in filenames:
                add(os.path.join(dirpath, fn))
    # 账户模式「整库备份落盘」产物也计入占用（new 版本按 users/<uid> 分目录）。
    backups = (Path(os.environ.get("ELN_BACKUP_DOWNLOAD_DIR")
                    or (DATA_DIR.parent / "Downloads")) / "users" / uid)
    if backups.is_dir():
        for dirpath, _dirnames, filenames in os.walk(backups):
            for fn in filenames:
                add(os.path.join(dirpath, fn))
    # attachments 按目录实际占用计：含已删登记但尚未清理的孤儿文件。
    # 只有真正清理孤儿文件（或删除文件）后，配额才会下降。
    attach = base / "attachments"
    if attach.is_dir():
        for dirpath, _dirnames, filenames in os.walk(attach):
            for fn in filenames:
                add(os.path.join(dirpath, fn))
    sig = (fcount, latest, total)
    cached = _usage_cache.get(uid)
    if cached is not None and cached[0] == sig:
        return cached[1]
    mb = total / (1024 * 1024)
    _usage_cache[uid] = (sig, mb)
    return mb


_usage_cache: dict[str, tuple[tuple, float]] = {}


def invalidate_usage_cache(uid: str | None = None) -> None:
    """写文件后失效占用缓存；不传 uid 就全清。"""
    if uid is None:
        _usage_cache.clear()
    else:
        _usage_cache.pop(uid, None)


def quota_state(uid: str) -> dict:
    user = get_user(uid)
    quota = int(user.get("quota_mb") or 0) if user else 0
    used = usage_mb(uid)
    return {"used": round(used, 1), "quota": quota,
            "left": round(max(0.0, quota - used), 1) if quota else None}


def overview() -> dict:
    """管理员面板用：账户列表 + 占用 + 模式状态。"""
    items = []
    for u in list_users():
        u["used_mb"] = round(usage_mb(u["id"]), 1)
        items.append(u)
    return {
        "auth_on": auth_on(),
        "users": items,
        "admin": admin_record(),
        "data_dir": str(USERS_DIR),
    }


def quota_blocker(uid: str, extra_mb: float = 0.0) -> str | None:
    """配额满了（或本次将超出）返回一句人话，没满返回 None。

    2026-12-19：extra_mb 是「本次要上传的大小」；检查时把它算进去，
    否则临界账号可以一次上传把空间顶爆。
    """
    st = quota_state(uid)
    extra = max(0.0, float(extra_mb or 0))
    if not st["quota"]:
        return None
    if extra > 0:
        if st["used"] + extra > st["quota"]:
            return (f"账户空间不足（已用 {st['used']:.1f} MB，本次需 {extra:.1f} MB，"
                    f"配额 {st['quota']} MB）：先清理附件（含未登记附件），"
                    "或让管理员调大配额")
    elif st["used"] >= st["quota"]:
        return (f"账户空间已满（{st['used']:.1f} / {st['quota']} MB）："
                "先清理附件（含未登记附件），或让管理员调大配额")
    return None


# ---------------------------------------------------------------- 账户操作

def _check_name(name: str) -> str:
    name = (name or "").strip()
    if len(name) < MIN_NAME:
        raise AuthError("账户名至少 2 个字符")
    if len(name) > 32:
        raise AuthError("账户名最多 32 个字符")
    return name


def _check_password(password: str) -> str:
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"密码至少 {MIN_PASSWORD} 位")
    return password


def _create_user_locked(data: dict, name: str, password: str,
                        role: str = ROLE_USER, quota_mb: int = 0) -> dict:
    """调用方已持有 _AUTH_LOCK 且已把 accounts.json 读成可变 data。"""
    name = _check_name(name)
    _check_password(password)
    if any(u["name"].lower() == name.lower() for u in data["users"]):
        raise AuthError("账户已存在")
    if role == ROLE_ADMIN and any(u.get("role") == ROLE_ADMIN for u in data["users"]):
        # 第一个即管理员，之后再建管理员只能靠改角色（避免误建多个）
        role = ROLE_USER
    uid = "u_" + secrets.token_hex(4)
    salt = secrets.token_hex(8)
    # 对齐 22_ELN：第一个账户 data_dir="" —— 直接用原来的 eln.db / attachments，
    # 这样开启账户模式后之前的实验记录照常可读；子账号才各建一套独立空库。
    is_first = not data["users"]
    data_dir = "" if is_first else f"users/{uid}"
    rec = {"id": uid, "name": name, "salt": salt, "hash": _hash(password, salt),
           "role": role, "quota_mb": max(0, int(quota_mb or 0)), "created": _now(),
           "data_dir": data_dir}
    data["users"].append(rec)
    _save(data)
    if data_dir:                          # 子账号建空目录；管理员沿用旧库不新建
        user_dir(uid).mkdir(parents=True, exist_ok=True)
    if role == ROLE_ADMIN:                # 管理员才写可找回副本（对齐 22_ELN）
        _write_recover(uid, password)
    return _public(rec)


@locked
def create_user(name: str, password: str, role: str = ROLE_USER,
                quota_mb: int = 0) -> dict:
    return _create_user_locked(_load(), name, password, role, quota_mb)


@locked
def create_first_admin(name: str, password: str) -> dict:
    """原子化创建首个管理员：检查“尚无账户”与创建在同一把账户锁内。

    两个不同用户名的并发 /api/auth/register 只有一个能通过；后到者得到
    AuthConflict（403），不会再被 create_user 自动降级成可登录的子账号。
    """
    data = _load()
    if data["users"]:
        raise AuthConflict("已经存在管理员，新账号请在「设置 → 账户」里由管理员创建")
    return _create_user_locked(data, name, password, role=ROLE_ADMIN)


@locked
def set_password(uid: str, password: str) -> None:
    _check_password(password)
    data = _load()
    for u in data["users"]:
        if u["id"] == uid:
            u["salt"] = secrets.token_hex(8)
            u["hash"] = _hash(password, u["salt"])
            _save(data)
            # 先让旧会话失效，再写找回副本：找回副本写盘失败也不能留下
            # 「密码已改、旧会话仍有效」的窗口。
            _drop_sessions(uid)
            if u.get("role") == ROLE_ADMIN:
                try:
                    _write_recover(uid, password)   # 管理员找回副本跟着更新
                except OSError:
                    _log.exception("更新管理员找回副本失败 uid=%s", uid)
            return
    raise AuthError("账户不存在")


@locked
def change_own_password(name: str, old: str, new: str) -> None:
    user = verify(name, old)
    if not user:
        raise AuthError("原密码不对")
    set_password(user["id"], new)


@locked
def rename_user(uid: str, new_name: str) -> dict:
    new_name = _check_name(new_name)
    data = _load()
    if any(u["id"] != uid and u["name"].lower() == new_name.lower() for u in data["users"]):
        raise AuthError("已有同名账户")
    for u in data["users"]:
        if u["id"] == uid:
            u["name"] = new_name
            _save(data)
            return _public(u)
    raise AuthError("账户不存在")


@locked
def delete_user(uid: str) -> dict:
    data = _load()
    target = next((u for u in data["users"] if u["id"] == uid), None)
    if target is None:
        raise AuthError("账户不存在")
    if target.get("role") == ROLE_ADMIN:
        admins = [u for u in data["users"] if u.get("role") == ROLE_ADMIN]
        if len(admins) <= 1:
            raise AuthError("至少保留一个管理员，不能删自己")
    kept = str(user_dir(uid))         # 删前先算好目录（删后 _record 查不到这个人）
    data["users"] = [u for u in data["users"] if u["id"] != uid]
    _save(data)
    _drop_sessions(uid)
    _drop_recover(uid)
    # 账号删了，数据目录留着（里面是实验记录，误删不可恢复）
    return {"ok": True, "kept_dir": kept}


@locked
def set_quota(uid: str, quota_mb: int) -> dict:
    data = _load()
    for u in data["users"]:
        if u["id"] == uid:
            u["quota_mb"] = max(0, min(MAX_QUOTA, int(quota_mb or 0)))
            _save(data)
            return _public(u)
    raise AuthError("账户不存在")


@locked
def set_role(uid: str, role: str) -> dict:
    if role not in (ROLE_ADMIN, ROLE_USER):
        raise AuthError("角色只能是 admin / user")
    data = _load()
    target = next((u for u in data["users"] if u["id"] == uid), None)
    if target is None:
        raise AuthError("账户不存在")
    if target.get("role") == ROLE_ADMIN and role != ROLE_ADMIN:
        admins = [u for u in data["users"] if u.get("role") == ROLE_ADMIN]
        if len(admins) <= 1:
            raise AuthError("至少保留一个管理员")
    target["role"] = role
    _save(data)
    if role != ROLE_ADMIN:                # 降级后不再保留可找回副本
        _drop_recover(uid)
    return _public(target)


@locked
def update_user(uid: str, *, name: str | None = None, password: str | None = None,
                quota_mb: int | None = None, role: str | None = None) -> dict:
    """管理员一次改多项（改名/改密/配额/角色）：全部先校验，再一次保存。

    2026-12-19：避免「改名已保存、改密校验失败」留下半改状态。
    """
    data = _load()
    target = next((u for u in data["users"] if u["id"] == uid), None)
    if target is None:
        raise AuthError("账户不存在")
    old_role = target.get("role")
    new_name = target["name"]
    if name is not None:
        new_name = _check_name(name)
        if any(u["id"] != uid and u["name"].lower() == new_name.lower()
               for u in data["users"]):
            raise AuthError("已有同名账户")
    if password:
        _check_password(password)
    new_quota = target.get("quota_mb", 0)
    if quota_mb is not None:
        new_quota = max(0, min(MAX_QUOTA, int(quota_mb or 0)))
    new_role = old_role
    if role is not None:
        if role not in (ROLE_ADMIN, ROLE_USER):
            raise AuthError("角色只能是 admin / user")
        new_role = role
    if old_role == ROLE_ADMIN and new_role != ROLE_ADMIN:
        admins = [u for u in data["users"] if u.get("role") == ROLE_ADMIN]
        if len(admins) <= 1:
            raise AuthError("至少保留一个管理员")
    target["name"] = new_name
    target["quota_mb"] = new_quota
    target["role"] = new_role
    if password:
        target["salt"] = secrets.token_hex(8)
        target["hash"] = _hash(password, target["salt"])
    _save(data)
    if password:
        # 先撤销旧会话；恢复副本写入失败不能阻止旧会话失效
        _drop_sessions(uid)
        if new_role == ROLE_ADMIN:
            try:
                _write_recover(uid, password)
            except OSError:
                _log.exception("更新管理员找回副本失败 uid=%s", uid)
    if old_role == ROLE_ADMIN and new_role != ROLE_ADMIN:
        _drop_recover(uid)
    return _public(target)


# ---------------------------------------------------------------- 登录

def _verify_with_credential(name: str, password: str) -> tuple[dict | None, tuple[str, str] | None]:
    """校验口令，同时返回本次用于校验的 (hash, salt) 快照。

    hash/salt 只用于 login_ex 在发会话前复核账号是否刚被改密/重置，绝不外传。
    """
    target = (name or "").strip().lower()
    for u in _load()["users"]:
        if u.get("name", "").lower() == target:
            if secrets.compare_digest(u.get("hash", ""), _hash(password or "", u.get("salt", ""))):
                return _public(u), (u.get("hash", ""), u.get("salt", ""))
            return None, None
    # 用户不存在也做一次等价 PBKDF2，避免靠响应耗时枚举已注册用户名
    _hash(password or "", "eln2-dummy-salt")
    return None, None


def verify(name: str, password: str) -> dict | None:
    return _verify_with_credential(name, password)[0]


def login_ex(name: str, password: str) -> tuple[str | None, dict | None]:
    """登录并返回 (token, 用户公开信息)；只做一次 PBKDF2 校验。

    不能在全局账户锁内做 PBKDF2：登录接口未认证，锁会被随机用户名请求占满，
    所有已登录请求的 session_user/_load 都跟着排队（2026-12-30 审查）。
    verify 内部只在校内读档案时短暂持锁，哈希计算在锁外；会话写入再短暂持锁。
    """
    user, credential = _verify_with_credential(name, password)
    if not user:
        return None, None
    token = secrets.token_urlsafe(24)
    with _AUTH_LOCK:
        # 关键：PBKDF2 在锁外完成，但发会话前必须在锁内确认口令没有被并发重置。
        # 否则「旧口令校验通过 → 管理员改密并踢会话 → 本次登录写入新会话」会让
        # 旧口令在重置后仍拿到有效 token（2026-12-30 复审 R1）。
        fresh = next((u for u in _load_unlocked()["users"]
                      if u.get("id") == user["id"]), None)
        if fresh is None or (fresh.get("hash", ""), fresh.get("salt", "")) != credential:
            return None, None
        # 老账户（迁移前建的）没有找回副本：登录时补写，之后就能本机找回。
        # 在锁内复核后再写，避免用已被重置的旧口令覆盖找回副本。
        if fresh.get("role") == ROLE_ADMIN and not (RECOVERY_DIR / f"{fresh['id']}.txt").is_file():
            try:
                _write_recover(fresh["id"], password)
            except OSError:
                _log.exception("登录时补写管理员找回副本失败 uid=%s", fresh["id"])
        _sessions[token] = {"uid": user["id"], "exp": time.time() + SESSION_DAYS * 86400}
        _save_sessions()
    return token, user


def login(name: str, password: str) -> str | None:
    token, _user = login_ex(name, password)
    return token


def session_user(token: str | None) -> dict | None:
    if not token:
        return None
    with _AUTH_LOCK:
        item = _sessions.get(token)
        if not item:
            return None
        if item["exp"] < time.time():
            _sessions.pop(token, None)
            _save_sessions()
            return None
        uid = item["uid"]
    user = get_user(uid)              # 每次都查档案：改名/改角色/被删立刻生效
    if user is None:
        with _AUTH_LOCK:
            _sessions.pop(token, None)
            _save_sessions()
    return user


def logout(token: str | None) -> None:
    if not token:
        return
    with _AUTH_LOCK:
        if _sessions.pop(token, None):
            _save_sessions()


def _drop_sessions(uid: str) -> None:
    with _AUTH_LOCK:
        changed = False
        for token, item in list(_sessions.items()):
            if item.get("uid") == uid:
                _sessions.pop(token, None)
                changed = True
        if changed:
            _save_sessions()


# ---------------------------------------------------------------- 模式开关

@locked
def enable_auth(name: str, password: str) -> dict:
    """开启账户模式；还没有管理员就顺手建一个。"""
    user = admin_record()
    if user is None:
        user = create_user(name, password, role=ROLE_ADMIN)
    set_auth_on(True)
    return user


@locked
def disable_auth() -> None:
    set_auth_on(False)
