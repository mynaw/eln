# -*- coding: utf-8 -*-
"""CAS Common Chemistry API Key 更新接口（登录页使用）。

用途：key 到期后无需打开命令行工具，在登录页明文粘贴新 key ——
  1) 先做格式校验（不合规则在前端下方显示正确格式与申请地址）；
  2) 用新 key 直接实测 CAS 官方 /detail 接口，确认 key 有效（401/403 拒绝写入）；
  3) 校验通过后，保留现有 url/provider/origin，把新 key 用 Windows DPAPI
     （当前用户级，flags=0x01）加密写入 data/cas_api.enc，与 caslookup 解密一致。

安全：只返回掩码、不回显明文；写入前备份旧密文；全程不写明文 key 到磁盘。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import auth
from .config import DATA_DIR, ROOT, auth_on
from .net_guard import is_local_request

router = APIRouter(prefix="/api/cas-key")

# 与 09_运维脚本/update_cas_key.py 一致：当前 Windows 用户绑定
DPAPI_UI_FORBIDDEN = 0x01
KEY_RE = re.compile(r"^[A-Za-z0-9._-]{8,256}$")
FORMAT_HINT = (
    "正确格式：8–256 位字母、数字、点、下划线或连字符，不含空格/中文"
    "（CAS Common Chemistry 官方 token 通常为 40 位字母数字）。"
    "申请或续期：https://commonchemistry.cas.org/api-overview"
)
DEFAULT_CFG = {
    "provider": "cascc",
    "url": "https://commonchemistry.cas.org/direct-api",
    "origin": "https://commonchemistry.cas.org/api-overview",
}
SIBLING_JSON = ROOT.parent / "01_SMILES转Excel结构式" / "cas_api.json"
TEST_CAS = "50-00-0"

# 简单限流：同一 IP 60 秒内最多尝试 10 次，避免被刷官方 API 配额
_LOCK = threading.Lock()
_TRIES: dict[str, list[float]] = {}
_MAX_TRIES = 10
_WINDOW = 60.0


class KeyIn(BaseModel):
    key: str


def _mask(k: str) -> str:
    k = str(k or "")
    if not k:
        return "(空)"
    return (k[:4] + "..." + k[-4:]) if len(k) > 10 else "***"


def _read_enc(path: Path) -> dict | None:
    try:
        import win32crypt

        raw = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 0)[1]
        d = json.loads(raw.decode("utf-8-sig"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001 —— 换机器/换用户解不开
        return None


def _read_json(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8-sig"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _effective_key() -> str:
    """当前生效 key 的掩码展示（与 caslookup 优先级一致）。"""
    env = os.environ.get("CAS_API_KEY", "").strip()
    if env:
        return env
    enc = _read_enc(DATA_DIR / "cas_api.enc")
    if enc and enc.get("key"):
        return str(enc["key"]).strip()
    for p in (DATA_DIR / "cas_api.json", SIBLING_JSON):
        d = _read_json(p)
        if d and d.get("key"):
            return str(d["key"]).strip()
    return ""


def _base_cfg() -> dict:
    """取现有配置里的 url/provider/origin，不采用其中的旧 key。"""
    cfg = dict(DEFAULT_CFG)
    for k in ("url", "provider", "origin"):
        env = os.environ.get({"url": "CAS_API_URL", "provider": "CAS_PROVIDER",
                              "origin": "CAS_API_ORIGIN"}[k], "").strip()
        if env:
            cfg[k] = env
    for d in (_read_enc(DATA_DIR / "cas_api.enc"),
              _read_json(DATA_DIR / "cas_api.json"),
              _read_json(SIBLING_JSON)):
        if not d:
            continue
        for k in ("url", "provider", "origin"):
            v = str(d.get(k) or "").strip()
            if v and (k not in cfg or cfg[k] == DEFAULT_CFG.get(k)):
                cfg[k] = v
    return cfg


def _verify_online(url: str, origin: str, key: str) -> tuple[bool, str]:
    """用新 key 实测官方 detail 接口（绕过本地 CAS 缓存）。"""
    headers = {"User-Agent": "ELN/1.0", "Accept": "application/json",
               "X-API-KEY": key, "api-key": key}
    if origin:
        headers["x-origin"] = origin     # CAS CC 强制要求，缺了直接 401
    target = url.rstrip("/") + "/detail?cas_rn=" + TEST_CAS
    try:
        req = urllib.request.Request(target, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as r:
            if 200 <= r.status < 300:
                return True, ""
            return False, f"CAS 官方返回 HTTP {r.status}，请稍后重试"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, (
                "Key 无效或已过期（CAS 官方返回 %d）。" % e.code
                + FORMAT_HINT
            )
        return False, f"CAS 官方返回 HTTP {e.code}，请稍后重试"
    except Exception as e:  # noqa: BLE001
        return False, f"无法连接 CAS 官方服务完成校验（{type(e).__name__}），未保存，请检查网络后重试"


def _write_enc(cfg: dict) -> Path:
    """DPAPI 加密并原子写入 data/cas_api.enc，写入前备份旧密文。"""
    import win32crypt

    dst = DATA_DIR / "cas_api.enc"
    dst.parent.mkdir(parents=True, exist_ok=True)
    blob = win32crypt.CryptProtectData(
        json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8"),
        None, None, None, None, DPAPI_UI_FORBIDDEN,
    )
    if dst.is_file():
        bak = dst.with_name("cas_api.enc.bak_" + time.strftime("%Y%m%d_%H%M%S"))
        bak.write_bytes(dst.read_bytes())
    tmp = dst.with_name(dst.name + f".{os.getpid()}.tmp")
    try:
        tmp.write_bytes(blob)
        os.replace(tmp, dst)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise
    return dst


@router.get("/status")
def cas_key_status(request: Request) -> dict:
    """返回当前 key 的配置状态；掩码只给本机或管理员，不向匿名 LAN 暴露。"""
    k = _effective_key()
    user = auth.session_user(request.cookies.get(auth.COOKIE)) if auth_on() else None
    show_mask = is_local_request(request) or bool(auth_on() and auth.is_admin(user))
    return {"ok": True, "masked": _mask(k) if show_mask else "", "configured": bool(k),
            "format_hint": FORMAT_HINT,
            "env_override": bool(os.environ.get("CAS_API_KEY", "").strip())}


@router.post("")
def update_cas_key(request: Request, body: KeyIn) -> dict:
    """校验新 key 并加密保存；格式或官方认证不通过则拒绝写入。"""
    # CAS Key 是全局共享凭据：未登录 LAN 访客 / 非本机请求不能覆盖。
    # 登录页的匿名场景只允许本机（回环 peer + 回环 Host）；管理员登录后可从 LAN 更新。
    user = auth.session_user(request.cookies.get(auth.COOKIE)) if auth_on() else None
    if not is_local_request(request) and not (auth_on() and auth.is_admin(user)):
        raise HTTPException(403, "CAS Key 只能在本机更新，或由管理员登录后更新")
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    with _LOCK:
        hits = [t for t in _TRIES.get(ip, []) if now - t < _WINDOW]
        if len(hits) >= _MAX_TRIES:
            raise HTTPException(429, "尝试过于频繁，请 1 分钟后再试")
        hits.append(now)
        _TRIES[ip] = hits
        if len(_TRIES) > 2048:
            for k in list(_TRIES):
                if not _TRIES[k] or now - _TRIES[k][-1] >= _WINDOW:
                    _TRIES.pop(k, None)

    key = (body.key or "").strip()
    if not KEY_RE.match(key):
        raise HTTPException(400, "Key 格式不对。" + FORMAT_HINT)
    try:
        import win32crypt  # noqa: F401
    except ImportError:
        raise HTTPException(500, "当前运行环境缺少 pywin32，无法完成 DPAPI 加密")

    cfg = _base_cfg()
    ok, reason = _verify_online(cfg.get("url", ""), cfg.get("origin", ""), key)
    if not ok:
        raise HTTPException(400, reason)

    cfg["key"] = key
    try:
        dst = _write_enc(cfg)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"加密保存失败：{type(e).__name__}: {e}") from e

    # 清进程内缓存（CAS 查询缓存 + caslookup 内存缓存），让新 key 立即参与后续查询
    try:
        import caslookup  # noqa: PLC0415

        caslookup._cache = None
        caslookup._cache_mtime = None
    except Exception:  # noqa: BLE001
        pass

    note = "校验通过，已用 DPAPI 加密保存到 data/cas_api.enc（仅本机当前用户可解）。"
    if os.environ.get("CAS_API_KEY", "").strip():
        note += " 注意：当前设置了环境变量 CAS_API_KEY，优先级高于文件，需清除该环境变量后新 key 才生效。"
    return {"ok": True, "masked": _mask(key), "saved": str(dst), "note": note}
