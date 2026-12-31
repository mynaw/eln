# -*- coding: utf-8 -*-
"""用户数据备份：在 23_ELN2/user_backups/ 下为每次备份建独立目录。

设计要点
  * 每次备份目录名带时间戳 + 随机后缀，绝不覆写或撞上之前任何一次备份
    （同一秒内连点两次也互不影响）。
  * 数据库用 SQLite 在线备份 API（在写锁内），附件同时复制，避免库与附件错位。
  * 备份范围 = 当前生效库 eln.db + 附件 + 账户/会话/设置/找回/用户目录/导出目录，
    不含缓存（webview-profile）与日志；另附 manifest.json 说明该次备份内容。
  * 账户模式下仅管理员可备份（备份包含账户配置与会话）。
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import audit, auth
from . import config as app_config
from .config import DATA_DIR, FROZEN, ROOT, auth_on
from .service import open_store

router = APIRouter(prefix="/api/backup")

# 23 项目内的独立备份根目录（与 data/ 运行数据、_backups/ 源码备份分开）
# ELN_BACKUP_ROOT 仅供测试隔离，默认即 <23_ELN2>/user_backups
_APP_ROOT = Path(sys.executable).resolve().parent if FROZEN else ROOT
BACKUP_ROOT = Path(os.environ.get("ELN_BACKUP_ROOT") or str(_APP_ROOT / "user_backups"))

# 用户配置文件与用户数据子目录
CONFIG_FILES = (
    "accounts.json", "sessions.json", "settings.json",
    "cas_api.enc", "cas_cache.json",
)
DATA_SUBDIRS = ("recovery", "users", "exports")
_RETENTION_PRERESTORE = 10          # 自动预备份只保留最近 10 份
_RETENTION_MANUAL = 30              # 手动备份保留最近 30 份
_DB_SIDE_FILES = {"eln.db", "eln.db-wal", "eln.db-shm", "eln.db-journal"}


def _require_admin(request: Request) -> None:
    if auth_on() and not auth.is_admin(auth.session_user(request.cookies.get(auth.COOKIE))):
        raise HTTPException(403, "只有管理员能备份用户数据")


def _unique_dir(tag: str = "") -> Path:
    """建唯一备份目录；tag 用于标明特殊来源（如 ``prerestore`` = 恢复前自动备份）。"""
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    suffix = f"_{tag}" if tag else ""
    for _ in range(8):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = f"backup_{stamp}_{secrets.token_hex(4)}{suffix}"
        dst = BACKUP_ROOT / name
        try:
            dst.mkdir(parents=False, exist_ok=False)
            return dst
        except FileExistsError:
            continue
    raise HTTPException(500, "无法创建唯一备份目录，请重试")


def _copy_path(src: Path, dst: Path) -> int:
    """复制单个文件或目录，返回复制的文件数。"""
    if not src.exists():
        return 0
    n = 0
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return 1
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        rel = Path(root).relative_to(src)
        for f in files:
            s = Path(root) / f
            d = dst / rel / f
            d.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(s, d)
                n += 1
            except FileNotFoundError:
                continue                    # 并发删除的个别文件不致命
    return n


def _backup_sqlite(src_db: Path, dst_db: Path) -> None:
    """用 SQLite 在线备份 API 给任意用户库做一致性快照（不裸拷 db/wal/shm）。"""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(src_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(str(dst_db))
    try:
        src.backup(dst)
        dst.commit()
    finally:
        src.close()
        dst.close()


def _copy_users_tree(src: Path, dst: Path, *, skip_attachments: bool = False) -> int:
    """复制 users/ 下除 eln.db* 以外的文件（数据库另走 backup API）。

    skip_attachments=True 用于恢复阶段：附件由调用方按账户精确替换，避免
    这里的覆盖式复制把未在备份中的旧附件留下来（非精确恢复）。
    """
    n = 0
    if not src.is_dir():
        return 0
    for root, dirs, files in os.walk(src):
        rel_dir = Path(root).relative_to(src)
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        if skip_attachments and len(rel_dir.parts) == 1:
            # 只跳过 users/<uid>/attachments 这一层；<uid>/exports 等照常复制。
            dirs[:] = [d for d in dirs if d != "attachments"]
        rel = Path(root).relative_to(src)
        for f in files:
            if f in _DB_SIDE_FILES:
                continue
            s = Path(root) / f
            d = dst / rel / f
            d.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(s, d)
                n += 1
            except FileNotFoundError:
                continue
    return n


def _root_db_path() -> Path:
    """首个管理员（data_dir=""）的库路径；与 auth.user_db 同源，兼容 ELN_DB 覆盖。"""
    from .config import DB as LEGACY_DB
    return Path(os.environ.get("ELN_DB") or LEGACY_DB)


def _root_attach_dir() -> Path:
    """根库（首管理员/单用户）的 attachments 目录；与当前登录管理员无关。"""
    return _root_db_path().parent / "attachments"


def _read_manifest(src: Path) -> dict:
    try:
        data = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _layout_uid_from_path(p: str) -> str:
    """从 ``.../users/<uid>/attachments`` 或 ``.../users/<uid>/eln.db`` 取 uid。"""
    parts = [x for x in str(p or "").replace("\\", "/").split("/") if x]
    if (len(parts) >= 3 and parts[-3].lower() == "users"
            and parts[-1].lower() in ("attachments", "eln.db")):
        return parts[-2]
    return ""


def _top_attachments_owner(manifest: dict, accounts: dict[str, str]) -> tuple[bool, str | None]:
    """判断旧备份顶层 ``attachments/`` 属于根库还是某个旧子管理员。

    返回 ``(is_root, legacy_uid)``：
      * 新布局（manifest 带 ``attachments_layout=root-users-v2``）恒为根附件；
      * 无账户的旧单用户备份：顶层就是根附件；
      * 有主管理员时，根据旧 manifest 的 data_dir/attach_dir/db_path 判断：
        ``users/<uid>/...`` 说明是旧子管理员备份，不能覆盖根附件；
      * 无法判断时保守返回 False，宁可保留现状也不串户覆盖。
    """
    if manifest.get("attachments_layout") == "root-users-v2":
        return True, None
    if not accounts:
        return True, None
    if not any(dd == "" for dd in accounts.values()):
        return False, None
    if not manifest:
        return False, None
    data_dir = str(manifest.get("data_dir") or "")
    for key in ("attach_dir", "db_path"):
        p = str(manifest.get(key) or "")
        if not p:
            continue
        if data_dir:
            try:
                rel = os.path.relpath(
                    os.path.abspath(p), os.path.abspath(data_dir)).replace("\\", "/")
            except ValueError:
                rel = ""
            parts = [x for x in rel.split("/") if x and x != "."]
            if (len(parts) >= 2 and parts[0].lower() == "users"
                    and parts[-1].lower() in ("attachments", "eln.db")):
                uid = parts[1]
                if accounts.get(uid) not in (None, ""):
                    return False, uid
            if rel in ("attachments", "eln.db"):
                return True, None
        uid = _layout_uid_from_path(p)
        if uid:
            if accounts.get(uid) not in (None, ""):
                return False, uid
            # 看起来像 users/<uid>/... 但账户映射里没有：不能当根附件。
            return False, None
        if p.replace("\\", "/").rstrip("/").lower().endswith(
                ("/attachments", "/eln.db")):
            return True, None
    return False, None


def _snapshot_current(kind: str = "manual", restored_from: str = "",
                      store=None) -> tuple[Path, int]:
    """为当前数据做一份一致性快照，返回 (备份目录, 文件数)。失败清理半截目录。

    kind 写进 manifest.json 并体现在目录名上，用于区分手动备份与恢复前自动备份：
      * ``manual``     手动点「立即备份用户数据」，目录名 ``backup_<时间>_<随机>``
      * ``pre_restore`` 执行「从备份恢复」前自动做的一份，目录名带 ``_prerestore`` 后缀
    """
    pre = kind == "pre_restore"
    dst = _unique_dir("prerestore" if pre else "")
    try:
        # 写锁内同时完成数据库一致性快照与附件复制。传入 store 时调用方已持有
        # open_store() 写锁（恢复流程），复用同一连接，避免嵌套 open_store 日志/死锁。
        root_attach_src = _root_attach_dir()
        primary_uid = ""
        ctx = nullcontext((store, None)) if store is not None else open_store()
        with ctx as (st, _):
            db_src = Path(st.path)
            attach_src = Path(st.attach_dir)
            db_dst = dst / "eln.db"
            st.conn.commit()
            # 所有账户库都要一致快照（含被提升为管理员的子账户、在线子账户）。
            # 先枚举 accounts.json 中的账户，再补扫 users/ 下未被账户引用的旧库。
            user_dbs: dict[str, Path] = {}
            try:
                users = auth.list_users() if auth_on() else []
            except Exception:                       # noqa: BLE001
                users = []
            for u in users:
                try:
                    p = Path(auth.user_db(u["id"]))
                except Exception:                   # noqa: BLE001
                    continue
                if p.is_file():
                    user_dbs[u["id"]] = p
            # 首个管理员（data_dir=""）在根 data/eln.db；根快照固定取它，而不是
            # 当前登录管理员（可能是被提升的子账户）。
            primary = next((u for u in users if not u.get("data_dir")), None)
            primary_db = _root_db_path() if primary else None
            if primary_db is not None and primary_db.is_file():
                if os.path.abspath(str(primary_db)) == os.path.abspath(str(db_src)):
                    st.backup_to(str(db_dst))
                else:
                    _backup_sqlite(primary_db, db_dst)
            else:
                st.backup_to(str(db_dst))
            files = 1
            # 每个账户一份 users/<uid>/eln.db（含首管理员副本），恢复时按账户回写
            for uid, p in sorted(user_dbs.items()):
                target = dst / "users" / uid / "eln.db"
                target.parent.mkdir(parents=True, exist_ok=True)
                if os.path.abspath(str(p)) == os.path.abspath(str(db_src)):
                    st.backup_to(str(target))
                else:
                    _backup_sqlite(p, target)
                files += 1
            # 顶层 attachments 永远取根附件（首管理员/单用户），不再取当前登录者；
            # 被提升的子管理员执行备份时也不会漏掉主管理员附件。
            files += _copy_path(root_attach_src, dst / "attachments")
            db_path_str = str(db_src)
            attach_path_str = str(attach_src)
            root_attach_path_str = str(root_attach_src)
            primary_uid = primary["id"] if primary else ""

        for name in CONFIG_FILES:
            p = DATA_DIR / name
            if p.is_file():
                shutil.copy2(p, dst / name)
                files += 1
        for name in DATA_SUBDIRS:
            p = DATA_DIR / name
            if name == "users":
                files += _copy_users_tree(p, dst / name)   # DB 已在上面快照
            else:
                files += _copy_path(p, dst / name)

        manifest = {
            "app": "23_ELN2",
            "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "name": dst.name,
            "kind": kind,
            "note": ("恢复前自动备份（恢复开始前系统自动创建，不是手动备份）"
                     if pre else "手动备份（用户点击「立即备份用户数据」创建）"),
            "db_path": db_path_str,
            "attach_dir": attach_path_str,
            "root_attach_dir": root_attach_path_str,
            "root_admin_uid": primary_uid,
            "attachments_layout": "root-users-v2",
            "data_dir": str(DATA_DIR),
            "auth_on": auth_on(),
            "files": 0,                     # 写完 manifest 前按实际文件数回填
        }
        if pre and restored_from:
            manifest["restored_from"] = restored_from
        (dst / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        actual = sum(1 for p in dst.rglob("*") if p.is_file())
        manifest["files"] = actual
        (dst / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            _prune_backups()                  # 自动预备份只保留最近 N 份
        except Exception:                     # noqa: BLE001 —— 清理失败不影响备份
            pass
        return dst, actual
    except Exception:
        shutil.rmtree(dst, ignore_errors=True)   # 失败不留半截备份
        raise


@router.post("/user-data")
def backup_user_data(request: Request) -> dict:
    """立即备份用户数据到独立目录，返回该次备份路径与统计。"""
    _require_admin(request)
    dst, files = _snapshot_current()
    pruned = _prune_backups()
    bytes_ = 0
    for root, _, fs in os.walk(dst):
        for f in fs:
            try:
                bytes_ += (Path(root) / f).stat().st_size
            except OSError:
                pass
    mf = json.loads((dst / "manifest.json").read_text(encoding="utf-8"))
    return {"ok": True, "name": dst.name, "dir": str(dst),
            "files": files, "bytes": bytes_, "created": mf["created"],
            "pruned": pruned,
            "retention": {"manual": _RETENTION_MANUAL,
                          "pre_restore": _RETENTION_PRERESTORE}}


def _prune_backups() -> list[str]:
    """按保留策略清理最旧备份：自动预备份 10 份、手动 30 份。"""
    removed: list[str] = []
    try:
        dirs = sorted((d for d in BACKUP_ROOT.iterdir()
                       if d.is_dir() and _SAFE_NAME.match(d.name)),
                      key=lambda p: p.name, reverse=True)
    except OSError:
        return removed
    auto = [d for d in dirs if d.name.endswith("_prerestore")]
    manual = [d for d in dirs if not d.name.endswith("_prerestore")]
    for keep, group in ((_RETENTION_PRERESTORE, auto), (_RETENTION_MANUAL, manual)):
        for d in group[keep:]:
            shutil.rmtree(d, ignore_errors=True)
            if not d.exists():
                removed.append(d.name)
    return removed


@router.delete("/user-data/{name}")
def delete_user_backup(name: str, request: Request) -> dict:
    """删除一份用户备份（只允许 _SAFE_NAME 白名单内的目录名）。"""
    _require_admin(request)
    if not _SAFE_NAME.match(name or ""):
        raise HTTPException(400, "备份名称不合法")
    target = BACKUP_ROOT / name
    if not target.is_dir():
        raise HTTPException(404, "找不到该备份")
    shutil.rmtree(target)
    return {"ok": True, "name": name}


@router.get("/user-data/list")
def list_user_backups(request: Request) -> dict:
    """列出已有备份目录（最近 30 个），供设置页显示。

    与创建/打开目录一致：账户模式下只给管理员看（列表含磁盘路径与库路径）。
    """
    _require_admin(request)
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    items = []
    for d in sorted(BACKUP_ROOT.iterdir(), key=lambda p: p.name, reverse=True):
        if not d.is_dir() or not d.name.startswith("backup_"):
            continue
        mf = d / "manifest.json"
        # 旧备份没有 kind 字段：按命名后缀判断（老自动备份无后缀，只能当手动备份列出）
        info = {"name": d.name, "dir": str(d),
                "kind": "pre_restore" if d.name.endswith("_prerestore") else "manual"}
        if mf.is_file():
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
                info.update({k: m[k] for k in ("created", "files", "db_path", "kind",
                                               "restored_from", "note") if k in m})
            except (OSError, ValueError):
                pass
        items.append(info)
        if len(items) >= 30:
            break
    return {"ok": True, "dir": str(BACKUP_ROOT), "items": items,
            "retention": {"manual": _RETENTION_MANUAL,
                          "pre_restore": _RETENTION_PRERESTORE}}


@router.post("/user-data/open-folder")
def open_backup_folder(request: Request) -> dict:
    """在系统文件管理器中打开备份根目录（账户模式下仅管理员）。"""
    _require_admin(request)
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(BACKUP_ROOT))          # noqa: S606  Windows 资源管理器
    except Exception as exc:                    # noqa: BLE001
        raise HTTPException(500, f"打开备份目录失败：{exc}")
    return {"ok": True, "dir": str(BACKUP_ROOT)}


_SAFE_NAME = re.compile(r"^backup_\d{8}_\d{6}_[0-9a-f]{8}(?:_prerestore)?$")
_RESTORE_CONFIG = ("accounts.json", "sessions.json", "settings.json",
                   "cas_api.enc", "cas_cache.json")
_RESTORE_SUBDIRS = ("recovery", "users", "exports")


def _check_backup_db(db: Path) -> None:
    """只读校验备份库完整性（immutable=1 避免生成 shm/wal 污染备份目录）。"""
    try:
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            res = con.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            con.close()
    except Exception as exc:                    # noqa: BLE001
        raise HTTPException(400, f"备份数据库无法读取：{exc}") from exc
    if res != "ok":
        raise HTTPException(400, f"备份数据库校验失败：{res}")


class RestoreIn(BaseModel):
    name: str = ""


def _backup_accounts(src: Path) -> dict[str, str]:
    """读取备份自带的账户映射：uid → data_dir（恢复时决定每个库写回哪里）。"""
    p = src / "accounts.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text("utf-8"))
        out: dict[str, str] = {}
        for i, u in enumerate(data.get("users") or []):
            if u.get("id"):
                if "data_dir" in u:
                    dd = u.get("data_dir")
                else:
                    # 对齐 auth._migrate：老账户文件缺 data_dir 时首个继承根库，
                    # 其余落在 users/<uid>，避免全部错误映射到根库。
                    dd = "" if i == 0 else f"users/{u['id']}"
                out[str(u["id"])] = str(dd if dd is not None else "")
        return out
    except (OSError, ValueError, AttributeError):
        return {}


def _db_target_for(uid: str, data_dir: str) -> Path:
    """账户在磁盘上的库路径（按备份里的 data_dir 计算）。"""
    if data_dir == "":
        return _root_db_path()
    rel = data_dir.replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p and p != "."]
    if not parts or ".." in parts:
        return DATA_DIR / "users" / uid / "eln.db"
    return DATA_DIR.joinpath(*parts) / "eln.db"


def _restore_one_db(src_db: Path, target: Path, live=None) -> bool:
    """用 SQLite backup API 把一份备份库写进目标库（不替换 inode/不裸拷 wal）。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    uri = src_db.resolve().as_uri() + "?mode=ro&immutable=1"
    src = sqlite3.connect(uri, uri=True)
    try:
        if live is not None and os.path.abspath(str(target)) == os.path.abspath(str(live.path)):
            live.conn.commit()
            src.backup(live.conn)
            live.conn.commit()
            return True
        dst = sqlite3.connect(str(target), timeout=30)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
        return True
    finally:
        src.close()


def _migrate_target(target: Path, live=None) -> None:
    """补齐老备份缺的表/列，并归一附件路径/样品全局库（幂等）。"""
    import store as store_mod
    if live is not None and os.path.abspath(str(target)) == os.path.abspath(str(live.path)):
        live.conn.executescript(store_mod.SCHEMA)
        live._migrate()
        app_config.ensure_sign_table(Path(live.path))
        app_config.ensure_rtemplate_table(Path(live.path))
        live.conn.commit()
        return
    st2 = store_mod.Store(path=str(target), attach_dir=str(target.parent / "attachments"))
    try:
        st2.conn.executescript(store_mod.SCHEMA)
        st2._migrate()
        app_config.ensure_sign_table(Path(target))
        app_config.ensure_rtemplate_table(Path(target))
        st2.conn.commit()
    finally:
        st2.close()


def _replace_dir_contents(new_dir: Path, target: Path) -> int:
    """用 new_dir 的内容替换 target 目录内容（目录不存在则创建）。"""
    target.mkdir(parents=True, exist_ok=True)
    for child in target.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    n = 0
    if new_dir.is_dir():
        for child in new_dir.iterdir():
            dst = target / child.name
            if child.is_dir():
                shutil.copytree(child, dst)
                n += sum(1 for p in dst.rglob("*") if p.is_file())
            else:
                shutil.copy2(child, dst)
                n += 1
    return n


def _apply_backup(src: Path, live=None) -> int:
    """把备份 src 应用到当前数据（DB 走 backup API，附件/配置先 staging）。

    传入 live 时复用调用方已持有的 open_store() 写锁/连接（恢复流程），
    不再嵌套 open_store；失败抛异常，由 restore_user_data 在同锁内回滚。
    """
    import secrets as _secrets
    token = _secrets.token_hex(4)
    stage = DATA_DIR / f".restore-stage-{token}"
    if stage.exists():
        shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    try:
        # 1) 先把备份附件/配置复制到暂存区，提前暴露磁盘满/文件损坏等问题
        st_attach = stage / "attachments"
        if (src / "attachments").is_dir():
            shutil.copytree(src / "attachments", st_attach)
        else:
            st_attach.mkdir()
        for fn in _RESTORE_CONFIG:
            p = src / fn
            if p.is_file():
                shutil.copy2(p, stage / fn)

        accounts = _backup_accounts(src)
        manifest = _read_manifest(src)
        top_is_root, legacy_top_uid = _top_attachments_owner(manifest, accounts)
        users_src = src / "users"
        copied = 0
        ctx = nullcontext((live, None)) if live is not None else open_store()
        with ctx as (live, _):
            live.conn.commit()
            targets: list[Path] = []
            restored_uids: set[str] = set()
            # 2) 逐个账户库回写（含首管理员副本、被提升的子管理员）
            if users_src.is_dir():
                for d in sorted(users_src.iterdir()):
                    if not d.is_dir() or not (d / "eln.db").is_file():
                        continue
                    uid = d.name
                    target = _db_target_for(uid, accounts.get(uid, f"users/{uid}"))
                    _restore_one_db(d / "eln.db", target, live)
                    targets.append(target)
                    restored_uids.add(uid)
            # 3) 旧备份兼容：首管理员库只在根 eln.db，users/ 里没有它的副本
            first_admin = next((u for u, dd in accounts.items() if dd == ""), None)
            root_src = src / "eln.db"
            if first_admin and first_admin not in restored_uids and root_src.is_file():
                target = _root_db_path()
                _restore_one_db(root_src, target, live)
                targets.append(target)
                restored_uids.add(first_admin)
            if (not accounts and root_src.is_file()
                    and not any(os.path.abspath(str(t)) == os.path.abspath(str(live.path))
                                for t in targets)):
                # 单用户模式 / 无账户映射：回到当前库（保持旧行为）
                _restore_one_db(root_src, Path(live.path), live)
                targets.append(Path(live.path))
            # 4) 迁移所有被恢复的库（补老备份缺表/列 + 附件相对路径归一）
            done: set[str] = set()
            for t in targets:
                key = os.path.abspath(str(t))
                if key in done:
                    continue
                done.add(key)
                _migrate_target(t, live)
            # 5) 根附件只回到根附件目录；旧子管理员备份的顶层附件不得覆盖根附件。
            if top_is_root:
                copied += _replace_dir_contents(st_attach, _root_attach_dir())
            for fn in _RESTORE_CONFIG:
                tgt = DATA_DIR / fn
                if (stage / fn).is_file():
                    tgt.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(stage / fn, tgt)
                    copied += 1
                elif tgt.exists():
                    tgt.unlink()
            # 6) 用户子目录（不含 DB 文件/附件）与 recovery/exports 覆盖
            copied += _copy_users_tree(users_src, DATA_DIR / "users",
                                       skip_attachments=True)
            # 7) 每个账户的附件从 users/<uid>/attachments 精确恢复到该账户的
            # 附件目录；不能再用当前登录者的 attach_dir 覆盖。
            empty_att = stage / "__empty_attachments__"
            for uid, data_dir in sorted(accounts.items()):
                if data_dir == "":
                    continue                    # 首管理员用上面的根附件
                target_att = _db_target_for(uid, data_dir).parent / "attachments"
                src_att = users_src / uid / "attachments"
                if (not src_att.is_dir() and legacy_top_uid == uid
                        and (src / "attachments").is_dir()):
                    # 旧子管理员备份：顶层 attachments 其实是该账户的，只在
                    # users/<uid>/attachments 缺失时作为兜底，绝不给根目录。
                    src_att = src / "attachments"
                copied += _replace_dir_contents(
                    src_att if src_att.is_dir() else empty_att, target_att)
            for dn in ("recovery", "exports"):
                p = src / dn
                if p.is_dir():
                    copied += _copy_path(p, DATA_DIR / dn)
        return copied
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _clear_after_restore() -> None:
    """恢复后清掉进程内缓存：设置/账户/会话/CAS/Store/路线/结构图。"""
    app_config._settings_cache["mtime"] = None
    app_config.invalidate_ensure_cache()
    auth._accounts_cache.update(sig=None, migrated=False)
    try:
        auth._load_sessions()
    except Exception:                       # noqa: BLE001
        auth._sessions.clear()
    try:
        import caslookup  # noqa: PLC0415
        caslookup._cache = None
    except Exception:                       # noqa: BLE001
        pass
    try:
        from . import service
        service.invalidate_store_cache()
    except Exception:                       # noqa: BLE001
        pass
    try:
        import routes_api  # noqa: PLC0415
        for attr in ("_cache", "_fp_cache"):
            c = getattr(routes_api, attr, None)
            if isinstance(c, dict):
                c.clear()
    except Exception:                       # noqa: BLE001
        pass
    try:
        from . import chemview
        for attr in ("_cache", "_svg_cache"):
            c = getattr(chemview, attr, None)
            if isinstance(c, dict):
                c.clear()
    except Exception:                       # noqa: BLE001
        pass


@router.post("/user-data/restore")
def restore_user_data(request: Request, body: RestoreIn) -> dict:
    """从指定备份恢复用户数据。

    安全设计：
      * 仅管理员；备份名严格校验，杜绝路径穿越；
      * 恢复前先为当前数据做一份独立自动备份（失败即中止，绝不裸恢复）；
      * 用 SQLite backup API 把每个账户库写回对应位置，再执行幂等迁移；
      * 附件/配置先复制到暂存区，DB 恢复后替换；中间任一步失败自动用
        auto_dir 回滚整机数据（DB + 附件 + 配置 + 用户库）；
      * 每个子账户库单独走 backup API，不裸拷 db/wal/shm。
    """
    _require_admin(request)
    name = (body.name or "").strip()
    if not _SAFE_NAME.match(name):
        raise HTTPException(400, "备份名称不合法")
    src = BACKUP_ROOT / name
    db_src = src / "eln.db"
    if not src.is_dir() or not db_src.is_file():
        raise HTTPException(404, "找不到该备份或备份缺少 eln.db")
    _check_backup_db(db_src)

    # 预恢复快照、应用恢复、失败回滚必须共用同一把写锁/同一个连接：
    # 三者之间不允许其他请求提交，否则回滚会退回到快照时点并丢掉中间写入。
    # _clear_after_restore 必须在写锁释放后执行（缓存/连接清理）。
    auto_dir = None
    files = 0
    apply_err = None
    rollback_err = None
    with open_store() as (live, _):
        auto_dir, _ = _snapshot_current("pre_restore", name, store=live)
        try:
            files = _apply_backup(src, live=live)
        except Exception as exc:                # noqa: BLE001
            apply_err = exc
            try:
                live.conn.rollback()
            except Exception:                   # noqa: BLE001
                pass
            try:
                # 恢复可能已经改写了 DB/附件的一部分；用恢复前自动备份整体回滚。
                _apply_backup(auto_dir, live=live)
            except Exception as exc2:           # noqa: BLE001
                rollback_err = exc2

    _clear_after_restore()
    if rollback_err is not None:
        raise HTTPException(
            500,
            f"恢复失败，且自动回滚失败。请立即从自动备份 {auto_dir.name} 手工恢复。"
            f" 原错误：{apply_err}；回滚错误：{rollback_err}",
        ) from apply_err
    if apply_err is not None:
        raise HTTPException(
            500,
            f"恢复失败，已自动回滚到恢复前状态（自动备份 {auto_dir.name}）：{apply_err}",
        ) from apply_err

    # 审计记录写在恢复后的库里（若恢复的是旧备份，首次 open_store 会补建新表）。
    # 审计失败不能反过来否定已经成功的恢复，所以吞掉异常。
    try:
        with open_store() as (st_after, _):
            audit.append(st_after.conn, "restore", "backup", None,
                         f"从备份恢复用户数据：{name}",
                         after={"backup": name, "auto_backup": auto_dir.name,
                                "files": files})
    except Exception:                           # noqa: BLE001
        pass

    mf = {}
    mfp = src / "manifest.json"
    if mfp.is_file():
        try:
            mf = json.loads(mfp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"ok": True, "name": name, "auto_backup": auto_dir.name,
            "auto_backup_kind": "pre_restore",
            "files": files, "created": mf.get("created", ""),
            "note": "恢复完成；请刷新页面以加载还原后的数据。"}
