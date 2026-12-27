# -*- coding: utf-8 -*-
"""回归：会话持久化（auth/auth_session 拆分后必须共用同一份 _sessions）
与通用 JSON 请求体上限（未特殊处理 /api 路径的 POST 也要有上限）。

文件名以 test_zz_ 开头：确保在 test_security 之后导入（复用其临时环境）。
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import auth, auth_session
from app.main import app


class SessionPersistenceTest(unittest.TestCase):
    def test_login_session_survives_restart_and_logout_is_persisted(self):
        tmp = Path(tempfile.mkdtemp(prefix="eln2-sess-"))
        cache_before = dict(auth._accounts_cache)
        sessions_before = dict(auth_session._sessions)
        try:
            with mock.patch.object(auth_session, "SESSIONS_FILE", tmp / "sessions.json"), \
                    mock.patch.object(auth, "ACCOUNTS", tmp / "accounts.json"), \
                    mock.patch.object(auth, "USERS_DIR", tmp / "users"), \
                    mock.patch.object(auth, "RECOVERY_DIR", tmp / "recovery"):
                auth._accounts_cache.update(sig=None, data={"users": []}, migrated=False)
                auth_session._sessions.clear()
                auth.create_user("zz_user", "secret123", role=auth.ROLE_ADMIN)
                token, _me = auth.login_ex("zz_user", "secret123")
                self.assertTrue(auth.session_user(token))

                # 模拟进程重启：内存清空 → 从磁盘恢复
                auth_session._sessions.clear()
                auth_session._load_sessions()
                self.assertTrue(auth.session_user(token))

                auth.logout(token)
                auth_session._sessions.clear()
                auth_session._load_sessions()
                self.assertFalse(auth.session_user(token))
        finally:
            auth._accounts_cache.clear()
            auth._accounts_cache.update(cache_before)
            auth_session._sessions.clear()
            auth_session._sessions.update(sessions_before)
            shutil.rmtree(tmp, ignore_errors=True)


class BodyLimitTest(unittest.TestCase):
    def test_default_json_body_limit_rejects_huge_post(self):
        client = TestClient(app)
        resp = client.post("/api/auth/login",
                           json={"name": "x", "password": "y" * (9 * 1024 * 1024)})
        self.assertEqual(resp.status_code, 413)


if __name__ == "__main__":
    unittest.main()
