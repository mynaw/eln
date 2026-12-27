# -*- coding: utf-8 -*-
"""会话持久化：加密存 sessions.json（由 auth.py 拆出）。"""
from __future__ import annotations

import json
import secrets
import threading
import time

from .auth_crypto import protect, unprotect
from .config import DATA_DIR

SESSIONS_FILE = DATA_DIR / "sessions.json"
_AUTH_LOCK = threading.RLock()
# token → {uid, exp}。唯一一份会话表：auth.py 直接 import 这个 dict 来读写，
# 不能再各自 `_sessions = {}`（拆模块时曾各持一份 → 落盘永远是空的、
# 重启后全员掉登录）。
_sessions: dict[str, dict] = {}


def _load_sessions() -> None:
    """从磁盘恢复未过期会话；必须就地改 _sessions（别重新绑定变量）。"""
    with _AUTH_LOCK:
        if not SESSIONS_FILE.is_file():
            _sessions.clear()
            return
        try:
            data = json.loads(unprotect(SESSIONS_FILE.read_text("utf-8").strip()).decode("utf-8"))
            now = time.time()
            keep = {k: v for k, v in data.items()
                    if isinstance(v, dict) and float(v.get("exp", 0)) > now}
            _sessions.clear()
            _sessions.update(keep)
            if len(_sessions) != len(data):
                _save_sessions()
        except Exception:                                   # noqa: BLE001
            _sessions.clear()                               # 换机器 / 文件坏了 → 当没登录


def _save_sessions() -> None:
    with _AUTH_LOCK:
        SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        # 临时文件名带随机后缀：并发保存不会互相踩同一个 .tmp
        tmp = SESSIONS_FILE.with_name(SESSIONS_FILE.name + f".{secrets.token_hex(4)}.tmp")
        tmp.write_text(protect(json.dumps(_sessions).encode("utf-8")), "utf-8")
        tmp.replace(SESSIONS_FILE)


_load_sessions()                              # 模块加载时恢复 15 天内的会话

# ---------------------------------------------------------------- 存取

# accounts.json 的 mtime 缓存：账户模式下 session_user() 每个请求都会
# get_user() → _load()，之前每次都读盘解析 JSON。文件没变就直接复用，
# 账户增删改走 _save() 会更新 mtime，缓存自然失效。

