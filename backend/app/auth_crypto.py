# -*- coding: utf-8 -*-
"""DPAPI 机器绑定加密 + PBKDF2 密码哈希（由 auth.py 拆出）。"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets

SALT = b"eln2-local-auth-v1"
DPAPI_UI_FORBIDDEN = 0x01
ITER = 120_000


def _machine_guid() -> bytes:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Cryptography") as k:
            value, _ = winreg.QueryValueEx(k, "MachineGuid")
            return str(value).encode("utf-8")
    except Exception:
        import getpass
        import platform
        return (platform.node() + "|" + getpass.getuser()).encode("utf-8")


def _fernet_key() -> bytes:
    raw = hashlib.pbkdf2_hmac("sha256", _machine_guid(), SALT, 100_000, 32)
    return base64.urlsafe_b64encode(raw)


def protect(data: bytes) -> str:
    try:
        import win32crypt
        # flags=0x01 (UI_FORBIDDEN) 且不带 LOCAL_MACHINE → 绑定当前 Windows 用户
        blob = win32crypt.CryptProtectData(data, None, None, None, None, DPAPI_UI_FORBIDDEN)
        return "dpapi:" + base64.b64encode(blob).decode("ascii")
    except Exception:
        from cryptography.fernet import Fernet
        return "fernet:" + Fernet(_fernet_key()).encrypt(data).decode("ascii")


def unprotect(text: str) -> bytes:
    if not text:
        raise AuthError("没有可用的密文")
    try:
        if text.startswith("dpapi:"):
            import win32crypt
            blob = base64.b64decode(text[6:])
            # 不传 flags：旧版机器级密文仍能解（同一用户），新版用户级只对本用户可解
            return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]
        if text.startswith("fernet:"):
            from cryptography.fernet import Fernet, InvalidToken
            try:
                return Fernet(_fernet_key()).decrypt(text[7:].encode("ascii"))
            except InvalidToken as exc:
                raise AuthError("这台机器不是创建该账户的机器。") from exc
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError("密文在这台机器上解不开（换过机器或重装过系统？）。") from exc
    raise AuthError("未知的密文格式。")


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                               salt.encode("utf-8"), ITER).hex()


