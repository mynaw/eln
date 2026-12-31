# -*- coding: utf-8 -*-
"""运行时配置：数据库、23 自有化学库 vendor/elncore、前端产物。

三种运行方式：
  * 源码开发：`python backend/run_dev.py`
  * 桌面壳：`python backend/shell.py`
  * 打包版（PyInstaller）：前端、Ketcher、elnlib 都在 `_MEIPASS`，
    数据默认放 exe 同目录的 `data/eln.db`。

环境变量：
    ELN_DB    数据库路径（默认 data/eln.db，本项目自有库；可用环境变量覆盖）
"""
from __future__ import annotations

import contextvars
import json
import os
import sys
import threading
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))

HERE = Path(__file__).resolve().parent          # backend/app
ROOT = HERE.parent.parent                       # 23_ELN2
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))   # 打包后是解包目录

if FROZEN:
    EXE_DIR = Path(sys.executable).resolve().parent
    DATA_DIR = EXE_DIR / "data"
    FRONTEND_DIST = BUNDLE / "frontend" / "dist"
    KETCHER_DIST = BUNDLE / "ketcher" / "dist"
    DEFAULT_SRC = str(BUNDLE / "elnlib")
    DEFAULT_DB = str(DATA_DIR / "eln.db")
else:
    DATA_DIR = ROOT / "data"
    FRONTEND_DIST = ROOT / "frontend" / "dist"
    KETCHER_DIST = ROOT / "ketcher" / "dist"
    DEFAULT_SRC = str(Path(__file__).resolve().parent.parent / "vendor" / "elncore")
    # 2026-11-25 起用本项目自有的库（已从 22_ELN 复制一份过来），
    # 与打包版统一；附件目录跟随库路径 = data/attachments。
    DEFAULT_DB = str(DATA_DIR / "eln.db")

DATA_DIR = Path(os.environ.get("ELN_DATA") or DATA_DIR)
SRC = Path(DEFAULT_SRC)                 # 23 自有化学库，绝不读 ELN_SRC
DB = Path(os.environ.get("ELN_DB") or DEFAULT_DB)


# 多账户模式：每个请求把自己的库路径放进 contextvar，db_path() 优先读它
_DB_OVERRIDE: contextvars.ContextVar = contextvars.ContextVar("eln_db_override", default=None)

# 账户模式开关：优先看环境变量（ELN_AUTH），否则读 data/settings.json，
# 这样「设置 → 账户」里就能开关，不必再改环境变量或重开程序。
SETTINGS_FILE = DATA_DIR / "settings.json"
_settings_cache: dict = {"mtime": None, "data": {}}
_SETTINGS_LOCK = threading.Lock()

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def _settings() -> dict:
    try:
        mtime = SETTINGS_FILE.stat().st_mtime
    except OSError:
        return {}
    if _settings_cache["mtime"] == mtime:
        return _settings_cache["data"]
    try:
        data = json.loads(SETTINGS_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    _settings_cache.update(mtime=mtime, data=data)
    return data


def auth_on() -> bool:
    """是否启用账户模式（登录 + 按账户隔离）。"""
    env = os.environ.get("ELN_AUTH", "").strip().lower()
    if env in _TRUE:
        return True
    if env in _FALSE:
        return False
    return bool(_settings().get("auth"))


def _write_settings(data: dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_name(SETTINGS_FILE.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(SETTINGS_FILE)
    _settings_cache["mtime"] = None      # 下次读文件


def set_auth_on(flag: bool) -> None:
    with _SETTINGS_LOCK:
        data = dict(_settings())
        data["auth"] = bool(flag)
        _write_settings(data)


# 归档密码：单用户模式用 settings.json 的传统键（兼容旧库）；
# 账户模式下按账户 id 分键存放，账户之间互不共享密码。
SIGN_PW_MIN = 8


def _env_sign_pw_hash() -> str:
    env = os.environ.get("ELN_SIGN_PW", "").strip()
    if not env:
        return ""
    import hashlib
    salt = "eln-archive"
    return salt + "$" + hashlib.pbkdf2_hmac(
        "sha256", env.encode("utf-8"), salt.encode("utf-8"), 100_000, 32).hex()


def sign_pw_from_env() -> bool:
    """归档密码是否由环境变量 ELN_SIGN_PW 固定（固定时不能通过界面修改）。"""
    return bool(_env_sign_pw_hash())


def sign_pw_hash(scope: str = "") -> str:
    """归档密码的 PBKDF2 哈希（`salt$hex`），没设置返回空串。

    scope 为空 = 单用户模式的默认密码；非空（账户 id）= 该账户专属密码。
    2026-12-19：账户专属密码不存在时回退到旧版全局 `sign_pw_hash`，避免升级后
    已有签名记录无法解锁；旧密码首次校验成功后会自动迁移到该账户名下。
    """
    env_hash = _env_sign_pw_hash()
    if env_hash:
        return env_hash
    data = _settings()
    if scope:
        hashes = data.get("sign_pw_hashes")
        if isinstance(hashes, dict):
            own = str(hashes.get(scope) or "")
            if own:
                return own
        return str(data.get("sign_pw_hash") or "")      # 旧全局密码回退
    return str(data.get("sign_pw_hash") or "")


def set_sign_pw(password: str, scope: str = "") -> None:
    """设置归档密码（只存哈希，不存明文）。"""
    import hashlib
    import secrets
    salt = secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000, 32).hex()
    with _SETTINGS_LOCK:
        data = dict(_settings())
        if scope:
            hashes = dict(data.get("sign_pw_hashes") or {})
            hashes[scope] = salt + "$" + digest
            data["sign_pw_hashes"] = hashes
        else:
            data["sign_pw_hash"] = salt + "$" + digest
        _write_settings(data)


def verify_sign_pw(password: str, scope: str = "") -> bool:
    """校验归档密码；未设置时返回 False（调用方给出明确提示）。

    账户模式下若命中的是旧版全局密码，校验成功后把同一哈希迁移到
    `sign_pw_hashes[scope]`（不重算明文），之后该账户独立使用自己的归档密码。
    """
    import hashlib
    import hmac
    stored = sign_pw_hash(scope)
    if not stored or "$" not in stored:
        return False
    salt, hexdigest = stored.split("$", 1)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000, 32).hex()
    ok = hmac.compare_digest(hexdigest, digest)
    if ok and scope and not _env_sign_pw_hash():
        with _SETTINGS_LOCK:
            data = dict(_settings())
            hashes = dict(data.get("sign_pw_hashes") or {})
            if not hashes.get(scope):
                hashes[scope] = stored
                data["sign_pw_hashes"] = hashes
                _write_settings(data)
    return ok


def auth_from_env() -> bool:
    """环境变量里写死了吗（写死时设置里的开关不生效）。"""
    return os.environ.get("ELN_AUTH", "").strip().lower() in (_TRUE | _FALSE)


def db_path() -> Path:
    override = _DB_OVERRIDE.get()
    if override:
        return Path(override)
    return Path(os.environ.get("ELN_DB") or DB)


def set_db_override(path: str | Path):
    return _DB_OVERRIDE.set(str(path))


def reset_db_override(token) -> None:
    _DB_OVERRIDE.reset(token)


def src_path() -> Path:
    """化学/导出实现所在目录：23 自有 vendor（不依赖 22）。

    即使外部指到 22_ELN 也无效——保证新功能与 22 解耦。
    """
    return SRC


# 已初始化过的库：path -> 初始化完成后的 mtime。
# 账户模式下 auth_guard 对每个请求都调 ensure_db()，而 Store 建表约 300ms，
# 不缓存的话每个已登录请求都白跑一遍（实测 10 并发排队 3 秒+）。
# 用 mtime 做 key：外部还原备份/换库导致文件变化时会自动重跑一次。
_ENSURED: dict[str, float] = {}
_ENSURE_LOCK = threading.Lock()


def invalidate_ensure_cache(path: str | Path | None = None) -> None:
    """外部替换库文件后主动清缓存（不传 path 就全清）。"""
    with _ENSURE_LOCK:
        if path is None:
            _ENSURED.clear()
        else:
            _ENSURED.pop(str(path), None)


def ensure_db() -> Path:
    """库不存在就建一个空库（带表结构 + 默认集合），保证首启不是白屏。

    同一路径初始化成功后按 mtime 缓存，重复调用直接返回——避免每个请求都
    重建一遍表结构（约 300ms）。库文件被外部改动（还原备份）时会自动重跑。
    """
    path = db_path()
    key = str(path)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = None

    if mtime is not None and _ENSURED.get(key) == mtime:
        return path

    with _ENSURE_LOCK:
        # 双检：并发首次访问时只让一个线程真正建表
        if mtime is not None and _ENSURED.get(key) == mtime:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        src = str(src_path())
        if src not in sys.path:
            sys.path.insert(0, src)
        import store  # noqa: PLC0415

        # 过一遍 Store：它会在老库上补新增列（如 reaction_components.mw）。
        # 只读 API 用的是裸 sqlite 连接，不走 Store 的迁移，所以必须在这里统一补。
        st = store.Store(path=str(path), attach_dir=str(path.parent / "attachments"))
        st.close()
        # 23 自有表（不放 22 的 store.py，保持新功能与 22 解耦）
        ensure_sign_table(path)
        ensure_rtemplate_table(path)
        # 记下初始化完成后的 mtime；下次同文件同 mtime 直接跳过
        try:
            _ENSURED[key] = path.stat().st_mtime
        except OSError:
            pass
    return path


def ensure_rtemplate_table(path: Path | None = None) -> None:
    """结构化反应模板表（23 自有，不依赖 22）。"""
    import sqlite3
    p = path or db_path()
    conn = sqlite3.connect(p)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reaction_templates (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL,
                conditions  TEXT DEFAULT '',
                components  TEXT NOT NULL DEFAULT '[]',
                blocks      TEXT NOT NULL DEFAULT '[]',
                created     TEXT
            )""")
        conn.commit()
    finally:
        conn.close()


def ensure_sign_table(path: Path | None = None) -> None:
    """建签名表（23 自有，老库自动补；不依赖 22 的 SCHEMA）。"""
    import sqlite3
    p = path or db_path()
    conn = sqlite3.connect(p)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS record_signatures (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_type   TEXT    NOT NULL,
                owner_id     INTEGER NOT NULL,
                signer       TEXT    NOT NULL,
                signed_at    TEXT    NOT NULL,
                content_hash TEXT    NOT NULL,
                status       TEXT    NOT NULL DEFAULT 'signed',
                unlocked_by  TEXT,
                unlocked_at  TEXT,
                reason       TEXT,
                meaning      TEXT    DEFAULT '作者',
                tsa_token    TEXT,
                tsa_url      TEXT,
                tsa_gen_time TEXT
            )""")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(record_signatures)")}
        for col, ddl in (("meaning", "TEXT DEFAULT '作者'"), ("tsa_token", "TEXT"),
                         ("tsa_url", "TEXT"), ("tsa_gen_time", "TEXT")):
            if col not in cols:
                conn.execute(f"ALTER TABLE record_signatures ADD COLUMN {col} {ddl}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sig_owner "
                     "ON record_signatures(owner_type, owner_id)")
        conn.commit()
    finally:
        conn.close()
