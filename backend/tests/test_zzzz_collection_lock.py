# -*- coding: utf-8 -*-
"""库级锁定回归：一键定稿/解锁、子库继承、批量签名归档与写入守卫。"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="eln2-clock-"))
atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, auth_session, config  # noqa: E402
from app.main import app  # noqa: E402

PW = "test-long-password"


class CollectionLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH", "ELN_SIGN_PW")}
        os.environ.pop("ELN_SIGN_PW", None)
        os.environ["ELN_DATA"] = str(TMP / "data")
        os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
        os.environ["ELN_AUTH"] = "0"
        cls._token = config.set_db_override(os.environ["ELN_DB"])
        cls._old_settings = config.SETTINGS_FILE
        config.SETTINGS_FILE = TMP / "data" / "settings.json"
        config._settings_cache["mtime"] = None
        config.ensure_db()
        cls.client = TestClient(app)
        assert cls.client.get("/api/collections").status_code == 200

    @classmethod
    def tearDownClass(cls):
        config.SETTINGS_FILE = cls._old_settings
        config._settings_cache["mtime"] = None
        config.reset_db_override(cls._token)
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _lib(self, name: str, kind: str = "reaction", parent: int | None = None) -> int:
        r = self.client.post("/api/collections", json={"name": name, "kind": kind, "parent_id": parent})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _reaction(self, title: str, cid: int) -> int:
        r = self.client.post("/api/reactions", json={"title": title, "collection_id": cid})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def test_lock_unlock_soft_and_default_lib_excluded(self):
        # [子库功能已注释 2026-12-30，代码保留待恢复]
        # child = self._lib("合成子库", parent=root)
        # rid_child = self._reaction("子反应", child)
        root = self._lib("合成总库")
        other = self._lib("其它反应库")
        rid_root = self._reaction("主反应", root)
        rid_other = self._reaction("旁库反应", other)

        r = self.client.post(f"/api/collections/{root}/lock", json={"locked": True})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertTrue(d["locked"])
        self.assertEqual(d["records"], 1)
        self.assertEqual(d["collections"], 1)

        # 记录只读
        self.assertEqual(self.client.patch(f"/api/reactions/{rid_root}", json={"title": "改"}).status_code, 423)
        self.assertEqual(self.client.get(f"/api/reactions/{rid_other}").status_code, 200)
        self.assertEqual(self.client.patch(f"/api/reactions/{rid_other}", json={"conditions": "THF"}).status_code, 200)
        # 禁止新增/移入/改名/删库
        self.assertEqual(self.client.patch(f"/api/reactions/{rid_other}", json={"collection_id": root}).status_code, 423)
        self.assertEqual(self.client.patch(f"/api/collections/{root}", json={"name": "改名"}).status_code, 423)
        self.assertEqual(self.client.delete(f"/api/collections/{root}").status_code, 423)
        # [子库功能已注释] 原断言：
        # self.assertEqual(self.client.patch(f"/api/reactions/{rid_child}", json={"title": "改"}).status_code, 423)
        # self.assertEqual(self.client.post("/api/reactions", json={"title": "新", "collection_id": child}).status_code, 423)
        # self.assertEqual(self.client.patch(f"/api/collections/{child}", json={"name": "改名"}).status_code, 423)
        # self.assertEqual(self.client.post("/api/collections", json={"name": "孙库", "kind": "reaction", "parent_id": child}).status_code, 423)
        # self.assertEqual(colls[child]["locked"], 0)  # 子库自身未锁，继承父库守卫

        colls = {c["id"]: c for c in self.client.get("/api/collections").json()["items"]}
        self.assertEqual(colls[root]["locked"], 1)
        # 两个默认库都不允许锁定或签名归档
        for c in colls.values():
            if c["is_default"]:
                self.assertEqual(
                    self.client.post(f"/api/collections/{c['id']}/lock", json={"locked": True}).status_code, 400)
                self.assertEqual(
                    self.client.post(f"/api/collections/{c['id']}/lock",
                                     json={"locked": True, "sign": True}).status_code, 400)
                self.assertEqual(
                    self.client.patch(f"/api/collections/{c['id']}", json={"name": "改名"}).status_code, 400)
                self.assertEqual(
                    self.client.request("DELETE", f"/api/collections/{c['id']}").status_code, 400)

        r = self.client.post(f"/api/collections/{root}/lock", json={"locked": False})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["records"], 1)
        self.assertEqual(self.client.patch(f"/api/reactions/{rid_root}", json={"conditions": "DMF"}).status_code, 200)
        # [子库功能已注释] 原断言：
        # self.assertEqual(self.client.patch(f"/api/reactions/{rid_child}", json={"conditions": "DMF"}).status_code, 200)
        # self.assertEqual(self.client.post("/api/reactions", json={"title": "解锁后新建", "collection_id": child}).status_code, 200)

    def test_batch_sign_archive_requires_archive_pw_and_unlock_keeps_signature(self):
        lib = self._lib("正式归档库")
        rid = self._reaction("归档反应", lib)
        bad = self.client.post(f"/api/collections/{lib}/lock",
                               json={"locked": True, "sign": True, "archive_pw": "short"})
        self.assertEqual(bad.status_code, 400)
        r = self.client.post(f"/api/collections/{lib}/lock",
                             json={"locked": True, "sign": True, "archive_pw": PW, "meaning": "批准"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["signed"])
        self.assertEqual(r.json()["records"], 1)
        self.assertTrue(r.json()["pw_set"])

        v = self.client.get(f"/api/sign/verify/reaction/{rid}").json()
        self.assertTrue(v["signed"] and v["match"])

        # 普通解锁与库解锁都不能绕过正式签名
        self.assertEqual(self.client.post("/api/lock", json={"kind": "reaction", "id": rid, "locked": False}).status_code, 423)
        u = self.client.post(f"/api/collections/{lib}/lock", json={"locked": False}).json()
        self.assertEqual(u["skipped_signed"], 1)
        self.assertEqual(self.client.patch(f"/api/reactions/{rid}", json={"title": "绕过"}).status_code, 423)
        self.assertEqual(self.client.post(f"/api/sign/unlock",
                                          json={"kind": "reaction", "id": rid, "password": "wrong"}).status_code, 401)
        ok = self.client.post("/api/sign/unlock",
                              json={"kind": "reaction", "id": rid, "password": PW, "reason": "补数据"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(self.client.patch(f"/api/reactions/{rid}", json={"title": "已补数据"}).status_code, 200)

    def test_sample_library_lock_independent_and_migration_idempotent(self):
        s_lib = self._lib("受锁药剂库", kind="sample")
        r_lib = self._lib("反应库甲")
        s = self.client.post("/api/samples", json={"name": "受锁药剂", "collection_id": s_lib})
        self.assertEqual(s.status_code, 200, s.text)
        sid = s.json()["id"]
        r = self.client.post("/api/reactions", json={"title": "反应甲", "collection_id": r_lib})
        rid = r.json()["id"]

        self.assertEqual(self.client.post(f"/api/collections/{s_lib}/lock", json={"locked": True}).status_code, 200)
        self.assertEqual(self.client.patch(f"/api/samples/{sid}", json={"purity": "99%"}).status_code, 423)
        self.assertEqual(self.client.post("/api/samples", json={"name": "新药剂", "collection_id": s_lib}).status_code, 423)
        self.assertEqual(self.client.patch(f"/api/reactions/{rid}", json={"conditions": "RT"}).status_code, 200)

        # 迁移重复执行不报错，已锁状态不丢失
        config.ensure_db()
        colls = {c["id"]: c for c in self.client.get("/api/collections").json()["items"]}
        self.assertEqual(colls[s_lib]["locked"], 1)
        self.assertEqual(self.client.post(f"/api/collections/{s_lib}/lock", json={"locked": False}).status_code, 200)
        self.assertEqual(self.client.patch(f"/api/samples/{sid}", json={"purity": "99%"}).status_code, 200)


class CollectionDeletePasswordTests(unittest.TestCase):
    """账户模式下，删除任意库必须输入当前账户登录密码。"""

    @classmethod
    def setUpClass(cls):
        from unittest import mock

        cls._env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH", "ELN_SIGN_PW")}
        os.environ.pop("ELN_SIGN_PW", None)
        cls._tmp = Path(tempfile.mkdtemp(prefix="eln2-delpw-"))
        data = cls._tmp / "data"
        data.mkdir(parents=True)
        os.environ["ELN_DATA"] = str(data)
        os.environ["ELN_DB"] = str(data / "eln.db")
        os.environ["ELN_AUTH"] = "1"
        cls._token = config.set_db_override(os.environ["ELN_DB"])
        cls._patches = [
            mock.patch.object(auth, "LEGACY_DB", data / "eln.db"),
            mock.patch.object(auth, "DATA_DIR", data),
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

    def test_delete_collection_requires_login_password(self):
        r = self.client.post("/api/collections", json={"name": "待删库", "kind": "reaction"})
        self.assertEqual(r.status_code, 200, r.text)
        cid = r.json()["id"]
        self.assertEqual(self.client.request("DELETE", f"/api/collections/{cid}").status_code, 401)
        self.assertEqual(self.client.request("DELETE", f"/api/collections/{cid}",
                                             json={"password": "wrong"}).status_code, 401)
        self.assertEqual(self.client.request("DELETE", f"/api/collections/{cid}",
                                             json={"password": PW}).status_code, 200)
        self.assertFalse(any(c["id"] == cid
                             for c in self.client.get("/api/collections").json()["items"]))


if __name__ == "__main__":
    unittest.main()
