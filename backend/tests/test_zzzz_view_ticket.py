# -*- coding: utf-8 -*-
"""桌面壳外部浏览器打开同源链接的短时票据回归。

pywebview 的 target="_blank" 会把附件/打印页交给系统浏览器，外部浏览器
不共享 WebView2 的 HttpOnly 登录 cookie。本测试验证：已登录前端签发的
短时票据能让外部浏览器正常读取附件，且票据不可跨路径/跨库使用。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, auth_session, config  # noqa: E402
from app.main import app  # noqa: E402
from app.service import open_store  # noqa: E402

PW = "test-long-password"


class ViewTicketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH", "ELN_SIGN_PW")}
        os.environ.pop("ELN_SIGN_PW", None)
        cls._tmp = Path(tempfile.mkdtemp(prefix="eln2-viewticket-"))
        data = cls._tmp / "data"
        data.mkdir(parents=True, exist_ok=True)
        os.environ["ELN_DATA"] = str(data)
        os.environ["ELN_DB"] = str(data / "eln.db")
        os.environ["ELN_AUTH"] = "1"
        cls._token = config.set_db_override(os.environ["ELN_DB"])
        cls._patches = [
            mock.patch.object(auth, "DATA_DIR", data),
            mock.patch.object(auth, "LEGACY_DB", data / "eln.db"),
            mock.patch.object(auth, "ACCOUNTS", data / "accounts.json"),
            mock.patch.object(auth, "USERS_DIR", data / "users"),
            mock.patch.object(auth, "RECOVERY_DIR", data / "recovery"),
            mock.patch.object(auth, "SESSIONS_FILE", data / "sessions.json"),
            mock.patch.object(auth_session, "SESSIONS_FILE", data / "sessions.json"),
            mock.patch.object(config, "SETTINGS_FILE", data / "settings.json"),
        ]
        for p in cls._patches:
            p.start()
        auth._accounts_cache.update(sig=None, data={"users": []}, migrated=False)
        auth._sessions.clear()
        config._settings_cache["mtime"] = None
        config.ensure_db()
        auth.enable_auth("admin", PW)
        cls.client = TestClient(app)
        r = cls.client.post("/api/auth/login", json={"name": "admin", "password": PW})
        assert r.status_code == 200, r.text
        cls.anonymous = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls._patches):
            p.stop()
        config.reset_db_override(cls._token)
        auth._accounts_cache.update(sig=None, data={"users": []}, migrated=False)
        auth._sessions.clear()
        config._settings_cache["mtime"] = None
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _attachment(self, tag: str) -> tuple[int, bytes]:
        content = f"ATTACHMENT-{tag}".encode("utf-8")
        with open_store() as (st, _):
            rid = st.conn.execute(
                "INSERT INTO reactions(title) VALUES (?)", (f"__vt_{tag}__",)
            ).lastrowid
            rel = f"__vt__/{tag}.txt"
            aid = st.conn.execute(
                "INSERT INTO attachments(owner_type, owner_id, kind, title, path) "
                "VALUES ('reaction',?,?,?,?)",
                (rid, "TXT", f"{tag}.txt", rel),
            ).lastrowid
            st.conn.commit()
        folder = Path(os.environ["ELN_DB"]).parent / "attachments" / "__vt__"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{tag}.txt").write_bytes(content)
        return aid, content

    def test_attachment_ticket_for_external_browser(self):
        aid_a, body_a = self._attachment("a")
        aid_b, _ = self._attachment("b")
        path_a = f"/api/attachment/{aid_a}"
        path_b = f"/api/attachment/{aid_b}"

        # 外部浏览器不带 cookie → 401 未登录（用户截图中的现象）
        r = self.anonymous.get(path_a)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["detail"], "未登录")

        # 已登录前端批量签票
        r = self.client.post("/api/view-tickets", json={"paths": [path_a, path_b, "/print/sample/1"]})
        self.assertEqual(r.status_code, 200, r.text)
        urls = r.json()["urls"]
        self.assertEqual(len(urls), 3)
        self.assertIn("ticket=", urls[path_a])

        # 外部浏览器带票据 → 200，拿到真实附件字节
        ok = self.anonymous.get(urls[path_a])
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.content, body_a)

        # 票据绑定路径：用 A 的票据访问 B → 401
        token_a = urls[path_a].split("ticket=")[1]
        bad = self.anonymous.get(f"{path_b}?ticket={token_a}")
        self.assertEqual(bad.status_code, 401)
        # 篡改票据 → 401
        self.assertEqual(self.anonymous.get(f"{path_a}?ticket=invalid-token").status_code, 401)

    def test_reject_unsafe_paths_and_single_mode(self):
        for bad in ("/api/auth/me", "//evil.example/a", "/api/attachment/../x", "/api/admin/users"):
            r = self.client.post("/api/view-tickets", json={"paths": [bad]})
            self.assertEqual(r.status_code, 400, (bad, r.text))

        # 单用户模式无需票据，直接返回原路径（ELN_AUTH 环境变量优先于设置文件）
        with mock.patch.dict(os.environ, {"ELN_AUTH": "0"}):
            r = self.client.post("/api/view-tickets", json={"paths": ["/api/attachment/1"]})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["urls"], {"/api/attachment/1": "/api/attachment/1"})


if __name__ == "__main__":
    unittest.main()
