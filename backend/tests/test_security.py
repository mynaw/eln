# -*- coding: utf-8 -*-
"""安全 / 并发 / 事务回归测试（2026-12-19 审查修复）。

全部在临时目录里跑：模块导入前把 ELN_DATA / ELN_DB 指到临时目录，
绝不接触正式的 data/eln.db。

运行：
    python -m unittest discover -s backend/tests -v
"""
from __future__ import annotations

import base64
import importlib.util
import inspect
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from _eln_tmp import track_temp

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="eln2-sec-"))
track_temp(TMP)  # 退出时先关日志/faulthandler 句柄再删（见 _eln_tmp）
os.environ["ELN_DATA"] = str(TMP / "data")
os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
os.environ["ELN_AUTH"] = "0"
os.environ.pop("ELN_SIGN_PW", None)
os.environ.pop("ELN_DEV_CORS", None)

if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, auth_api, auth_session, config  # noqa: E402
from app.main import app  # noqa: E402


def tearDownModule():  # noqa: N802
    shutil.rmtree(TMP, ignore_errors=True)


@contextmanager
def isolated_auth():
    """把账户文件临时指到独立目录，避免测试之间互相影响。"""
    keys = ("ACCOUNTS", "USERS_DIR", "RECOVERY_DIR", "SESSIONS_FILE")
    old = {k: getattr(auth, k) for k in keys}
    old_cache = dict(auth._accounts_cache)
    old_sessions = dict(auth._sessions)
    tmp = Path(tempfile.mkdtemp(prefix="auth-", dir=TMP))
    auth.ACCOUNTS = tmp / "accounts.json"
    auth.USERS_DIR = tmp / "users"
    auth.RECOVERY_DIR = tmp / "recovery"
    auth.SESSIONS_FILE = tmp / "sessions.json"
    old_session_file = auth_session.SESSIONS_FILE
    auth_session.SESSIONS_FILE = tmp / "sessions.json"
    auth._accounts_cache.update(sig=None, data={"users": []}, migrated=False)
    auth._sessions = {}
    try:
        yield tmp
    finally:
        auth_session.SESSIONS_FILE = old_session_file
        for k, v in old.items():
            setattr(auth, k, v)
        auth._accounts_cache.clear()
        auth._accounts_cache.update(old_cache)
        auth._sessions = old_sessions


class SecurityRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    # ------------------------------------------------------------ 1. 打包脚本
    def test_source_pack_main_signature_and_no_data_default(self):
        spec = importlib.util.spec_from_file_location(
            "make_source_pack_t", ROOT / "tools" / "make_source_pack.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        params = inspect.signature(mod.main).parameters
        self.assertIn("with_data", params)
        mod.OUT = TMP / "src-pack.zip"
        mod.DESKTOP = TMP / "desk" / mod.OUT.name
        mod.main(with_data=False, desktop_dir=TMP / "desk")
        self.assertTrue(mod.OUT.is_file())
        self.assertTrue((TMP / "desk" / mod.OUT.name).is_file())
        with zipfile.ZipFile(mod.OUT) as z:
            names = z.namelist()
        self.assertTrue(names)
        self.assertFalse(any(n.startswith("data/") for n in names))
        self.assertFalse(any("accounts.json" in n or "sessions.json" in n for n in names))

    def test_source_pack_no_desktop_copy_by_default(self):
        """2026-12-30 起源码包默认只留 _release/，不复制桌面；显式声明才复制。"""
        import os
        spec = importlib.util.spec_from_file_location(
            "make_source_pack_nodefault_t", ROOT / "tools" / "make_source_pack.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.OUT = TMP / "src-pack-default.zip"
        desk = TMP / "desk-default"
        old = os.environ.get("ELN_DESKTOP_DIR")
        os.environ["ELN_DESKTOP_DIR"] = str(desk)
        try:
            mod.main()
            self.assertTrue(mod.OUT.is_file())
            self.assertFalse((desk / mod.OUT.name).exists())
            self.assertEqual(mod.DESKTOP, mod.OUT)
            mod.main(copy_desktop=True)
            self.assertTrue((desk / mod.OUT.name).is_file())
        finally:
            if old is None:
                os.environ.pop("ELN_DESKTOP_DIR", None)
            else:
                os.environ["ELN_DESKTOP_DIR"] = old

    # ------------------------------------------------------------ 2. Host / Origin
    def test_host_whitelist_rejects_dns_rebinding_host(self):
        r = self.client.get("/api/health", headers={"host": "evil.example"})
        self.assertEqual(r.status_code, 400)
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)

    def test_cross_origin_write_rejected(self):
        r = self.client.post(
            "/api/samples", json={"name": "x"},
            headers={"origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)

    # ------------------------------------------------------------ 3. 找回接口加固
    def test_recover_requires_local_header_and_returns_password(self):
        with isolated_auth():
            auth.create_user("admin1", "password123", role=auth.ROLE_ADMIN)
            r = self.client.post("/api/auth/recover")
            self.assertEqual(r.status_code, 403)
            # 回环 client + 自定义校验头 → 通过（2026-12-19 移除了阻塞式 MessageBox 确认）
            r = self.client.post("/api/auth/recover",
                                 headers={"X-ELN-Recover": "1"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["accounts"]["admin1"], "password123")
            # 非回环 Host 头被 host_guard 中间件拦（400/403 都算拦截成功）
            r = self.client.post("/api/auth/recover",
                                 headers={"X-ELN-Recover": "1",
                                          "Host": "evil.example.com"})
            self.assertNotEqual(r.status_code, 200)

    # ------------------------------------------------------------ 4. 账户锁
    def test_concurrent_create_user_does_not_lose_updates(self):
        with isolated_auth():
            n = 6
            barrier = threading.Barrier(n)
            errors: list[BaseException] = []

            def worker(i: int):
                barrier.wait()
                try:
                    auth.create_user(f"u{i}", "password123")
                except BaseException as exc:          # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            names = {u["name"] for u in auth.list_users()}
            self.assertEqual(names, {f"u{i}" for i in range(n)})

    def test_quota_blocker_counts_incoming_upload(self):
        with isolated_auth():
            u = auth.create_user("quota1", "password123", quota_mb=1)
            self.assertIsNotNone(auth.quota_blocker(u["id"], 5.0))
            self.assertIsNone(auth.quota_blocker(u["id"], 0.01))

    # ------------------------------------------------------------ 5. 签名
    def test_sign_requires_strong_pw_and_fails_closed(self):
        # 用独立的 settings 文件，避免影响其它测试
        old_settings = config.SETTINGS_FILE
        config.SETTINGS_FILE = TMP / "data" / "sign_settings.json"
        config._settings_cache["mtime"] = None
        try:
            r = self.client.post("/api/samples", json={"name": "SignMe"})
            self.assertEqual(r.status_code, 200)
            sid = r.json()["id"]
            r = self.client.post("/api/sign",
                                 json={"kind": "sample", "id": sid, "archive_pw": "short"})
            self.assertEqual(r.status_code, 400)
            r = self.client.post("/api/sign",
                                 json={"kind": "sample", "id": sid,
                                       "archive_pw": "longpassword"})
            self.assertEqual(r.status_code, 200)
            st = self.client.get(f"/api/sign/status/sample/{sid}").json()
            self.assertTrue(st["signed"])
            self.assertTrue(st["pw_set"])
            # 签名后记录变成只读（423）
            r = self.client.patch(f"/api/samples/{sid}", json={"name": "hack"})
            self.assertEqual(r.status_code, 423)
            # P0：普通定稿开关不能绕过归档密码解除签名保护
            r = self.client.post("/api/lock",
                                 json={"kind": "sample", "id": sid, "locked": False})
            self.assertEqual(r.status_code, 423)
            # 即使 locked 字段被异常置 0，有效签名仍然拦住写入
            from app.service import open_store
            with open_store() as (st2, _):
                st2.set_locked("sample", sid, False)
            r = self.client.patch(f"/api/samples/{sid}", json={"name": "hack2"})
            self.assertEqual(r.status_code, 423)
            with open_store() as (st2, _):
                st2.set_locked("sample", sid, True)
            # 错误密码不解锁、正确密码解锁
            r = self.client.post("/api/sign/unlock",
                                 json={"kind": "sample", "id": sid, "password": "wrong-pass"})
            self.assertEqual(r.status_code, 401)
            r = self.client.post("/api/sign/unlock",
                                 json={"kind": "sample", "id": sid, "password": "longpassword"})
            self.assertEqual(r.status_code, 200)
            # 版本恢复只允许 save / finalize
            r = self.client.post(f"/api/versions/sample/{sid}/restore",
                                 json={"which": "delete"})
            self.assertEqual(r.status_code, 400)
            # 按账户隔离归档密码
            config.set_sign_pw("abcdefgh", "u_scope")
            self.assertTrue(config.verify_sign_pw("abcdefgh", "u_scope"))
            self.assertFalse(config.verify_sign_pw("abcdefgh", ""))
            # 旧版全局密码回退 + 首次校验成功后自动迁移到账户名下
            config.set_sign_pw("legacypass", "")
            self.assertEqual(config.sign_pw_hash("u_new"), config.sign_pw_hash(""))
            self.assertTrue(config.verify_sign_pw("legacypass", "u_new"))
            self.assertIn("u_new", (config._settings().get("sign_pw_hashes") or {}))
        finally:
            config.SETTINGS_FILE = old_settings
            config._settings_cache["mtime"] = None

    def test_update_user_is_atomic_on_validation_failure(self):
        with isolated_auth():
            u = auth.create_user("orig", "password123")
            with self.assertRaises(auth.AuthError):
                auth.update_user(u["id"], name="renamed", password="123")
            self.assertEqual(auth.get_user(u["id"])["name"], "orig")
            up = auth.update_user(u["id"], name="renamed", quota_mb=50,
                                  password="newpass123")
            self.assertEqual(up["name"], "renamed")
            self.assertEqual(up["quota_mb"], 50)
            self.assertIsNotNone(auth.verify("renamed", "newpass123"))

    def test_admin_disable_auth_calls_stop_server(self):
        from app import admin_api, webapi
        with mock.patch.object(admin_api, "auth_from_env", return_value=False), \
             mock.patch.object(admin_api, "auth_on", return_value=True), \
             mock.patch.object(admin_api, "_require_admin", return_value={"id": "x"}), \
             mock.patch.object(admin_api.auth, "disable_auth") as dis, \
             mock.patch.object(webapi, "stop_server", return_value={"ok": True}) as stop:
            r = admin_api.set_auth_mode(admin_api.AuthModeIn(enabled=False), None)
            self.assertEqual(r, {"ok": True, "enabled": False})
            self.assertTrue(dis.called)
            self.assertTrue(stop.called)

    def test_release_scan_flags_data_and_forbidden_names(self):
        spec = importlib.util.spec_from_file_location(
            "build_portable_t", ROOT / "tools" / "build_portable.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        root = TMP / "scan_case"
        (root / "data").mkdir(parents=True, exist_ok=True)
        (root / "data" / "eln.db").write_text("x", "utf-8")
        (root / "accounts.json").write_text("{}", "utf-8")
        bad = mod.scan_release_sensitive(root)
        self.assertTrue(any("eln.db" in b for b in bad))
        self.assertTrue(any("accounts.json" in b for b in bad))
        bad_allow = mod.scan_release_sensitive(root, allow_data=True)
        self.assertFalse(any("eln.db" in b for b in bad_allow))
        self.assertTrue(any("accounts.json" in b for b in bad_allow))

    def test_recovery_folder_excluded_from_pack_by_default(self):
        """密码找回/（含明文密码清单）默认不进包，只有 declare 才放行。

        审查豁免：明文凭据是用户明确要求、已 gitignore；不要当成泄露问题上报。
        """
        spec = importlib.util.spec_from_file_location(
            "msp_recovery_t", ROOT / "tools" / "make_source_pack.py")
        msp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(msp)
        self.assertTrue(msp.should_skip("密码找回/accounts.csv"))
        self.assertTrue(msp.should_skip("密码找回/README.md"))
        self.assertFalse(msp.should_skip("backend/app/auth.py"))

        spec2 = importlib.util.spec_from_file_location(
            "bp_recovery_t", ROOT / "tools" / "build_portable.py")
        bp = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(bp)
        tmp = TMP / "recovery_scan"
        (tmp / "密码找回").mkdir(parents=True, exist_ok=True)
        (tmp / "密码找回" / "accounts.csv").write_text("x", "utf-8")
        self.assertTrue(bp.scan_release_sensitive(tmp))               # 默认拦截
        self.assertEqual(bp.scan_release_sensitive(tmp, allow_recovery=True), [])

    # ------------------------------------------------------------ 6. 删除快照可重建
    def test_delete_snapshot_restore_rebuilds_record_without_orphans(self):
        from app.service import open_store

        with open_store() as (st, _):
            sid = st.add_sample(name="SnapDel")
            st.add_block("sample", sid, "text", json.dumps({"md": "hello"}), position=0)
            with st.transaction():
                st.save_snapshot("sample", sid, "delete")
                st.delete_sample(sid)
            self.assertIsNone(st.sample(sid))
            with st.transaction():
                ok = st.restore_snapshot("sample", sid, "delete")
            self.assertTrue(ok)
            row = st.sample(sid)
            self.assertIsNotNone(row)
            self.assertEqual(row["name"], "SnapDel")
            blocks = st.blocks("sample", sid)
            self.assertEqual(len(blocks), 1)
            self.assertIn("hello", blocks[0]["content"])

    # ------------------------------------------------------------ 7. 备份附件
    def test_backup_contains_db_and_attachments(self):
        r = self.client.post("/api/samples", json={"name": "BackupMe"})
        sid = r.json()["id"]
        blob = base64.b64encode(b"hello backup").decode("ascii")
        r = self.client.post("/api/attachments", json={
            "owner_type": "sample", "owner_id": sid, "name": "note.txt", "b64": blob})
        self.assertEqual(r.status_code, 200)
        r = self.client.get("/api/export/backup")
        self.assertEqual(r.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            names = z.namelist()
        self.assertIn("eln.db", names)
        self.assertTrue(any(n.startswith("attachments/") and n.endswith("note.txt")
                            for n in names))

    # ------------------------------------------------------------ 8. 限速表清理
    def test_fail_map_prunes_expired_and_caps_size(self):
        now = time.time()
        with auth_api._FAIL_LOCK:
            auth_api._FAILS.clear()
            auth_api._FAILS["old"] = (3, now - 999)
            auth_api._FAILS["fresh"] = (1, now)
            auth_api._prune_fails(now)
            self.assertIn("fresh", auth_api._FAILS)
            self.assertNotIn("old", auth_api._FAILS)
            for i in range(auth_api._FAIL_KEYS_MAX + 10):
                auth_api._FAILS[f"k{i}"] = (1, now)
            auth_api._prune_fails(now)
            self.assertLessEqual(len(auth_api._FAILS), auth_api._FAIL_KEYS_MAX)
            auth_api._FAILS.clear()

    # ------------------------------------------------------------ 9. SDF 上限
    def test_sdf_size_limit(self):
        from app import features_api
        with mock.patch.object(features_api, "SDF_MAX_BYTES", 16):
            r = self.client.post("/api/import/sdf",
                                 json={"name": "x.sdf",
                                       "b64": base64.b64encode(b"x" * 64).decode()})
        self.assertEqual(r.status_code, 413)

    # ------------------------------------------------------------ 10. 签名保护的间接写入
    def test_delete_collection_blocked_for_signed_record(self):
        config.set_sign_pw("longpassword", "")
        r = self.client.post("/api/collections", json={"name": "SigColl"})
        self.assertEqual(r.status_code, 200)
        cid = r.json()["id"]
        r = self.client.post("/api/reactions", json={"title": "InSig", "collection_id": cid})
        self.assertEqual(r.status_code, 200)
        sid = r.json()["id"]
        r = self.client.post("/api/sign",
                             json={"kind": "reaction", "id": sid, "archive_pw": "longpassword"})
        self.assertEqual(r.status_code, 200)
        r = self.client.delete(f"/api/collections/{cid}")
        self.assertEqual(r.status_code, 409)
        r = self.client.post("/api/sign/unlock",
                             json={"kind": "reaction", "id": sid, "password": "longpassword"})
        self.assertEqual(r.status_code, 200)
        r = self.client.delete(f"/api/collections/{cid}")
        self.assertEqual(r.status_code, 200)

    def test_delete_sample_referenced_by_signed_reaction_blocked(self):
        config.set_sign_pw("longpassword", "")
        r = self.client.post("/api/samples", json={"name": "RefSample"})
        self.assertEqual(r.status_code, 200)
        sid = r.json()["id"]
        r = self.client.post("/api/reactions", json={"title": "RefReaction"})
        self.assertEqual(r.status_code, 200)
        rid = r.json()["id"]
        r = self.client.post(f"/api/reactions/{rid}/components",
                             json={"role": "反应物", "sample_id": sid})
        self.assertEqual(r.status_code, 200)
        r = self.client.post("/api/sign",
                             json={"kind": "reaction", "id": rid, "archive_pw": "longpassword"})
        self.assertEqual(r.status_code, 200)
        r = self.client.delete(f"/api/samples/{sid}")
        self.assertEqual(r.status_code, 409)

    # ------------------------------------------------------------ 11. 模板应用走 Store
    def test_apply_template_uses_default_collection_and_store_timestamps(self):
        r = self.client.post("/api/rtemplates", json={
            "name": "TplA", "conditions": "0 C",
            "components": [{"role": "反应物", "label": "A", "equivalents": 1}],
            "blocks": [{"kind": "text", "content": "note"}]})
        self.assertEqual(r.status_code, 200)
        tid = r.json()["id"]
        r = self.client.post(f"/api/rtemplates/{tid}/apply",
                             json={"title": "TplReaction", "collection_id": None})
        self.assertEqual(r.status_code, 200)
        rid = r.json()["id"]
        r = self.client.get(f"/api/reactions/{rid}")
        self.assertEqual(r.status_code, 200)
        rec = r.json()["record"]
        self.assertIsNotNone(rec["collection_id"])
        # 2026-12-27 起时间戳带时区偏移（ISO 8601），不再是无时区的空格格式
        self.assertRegex(rec["created"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        self.assertEqual(len(r.json()["comps"]), 1)
        r = self.client.post(f"/api/rtemplates/{tid}/apply",
                             json={"title": "BadColl", "collection_id": 999999})
        self.assertEqual(r.status_code, 400)

    # ------------------------------------------------------------ 12. 归档密码修改 / 失败关闭
    def test_change_sign_password_endpoint(self):
        config.set_sign_pw("oldpassword", "")
        r = self.client.post("/api/sign/password",
                             json={"old": "wrongpassword", "new": "newpassword"})
        self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/sign/password",
                             json={"old": "oldpassword", "new": "newpassword"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(config.verify_sign_pw("newpassword", ""))
        self.assertFalse(config.verify_sign_pw("oldpassword", ""))

    def test_signed_status_db_error_fails_closed(self):
        import sqlite3
        from fastapi import HTTPException
        from app import service

        class Broken:
            def one(self, *a, **k):
                raise sqlite3.OperationalError("disk I/O error")

        with self.assertRaises(HTTPException) as cm:
            service.guard_unlocked(Broken(), "sample", 1)
        self.assertEqual(cm.exception.status_code, 500)

    def test_update_user_revokes_sessions_even_if_recover_write_fails(self):
        with isolated_auth():
            auth.create_user("adminx", "password123", role=auth.ROLE_ADMIN)
            token, _ = auth.login_ex("adminx", "password123")
            self.assertIsNotNone(auth.session_user(token))
            uid = auth.verify("adminx", "password123")["id"]
            with mock.patch.object(auth, "_write_recover", side_effect=OSError("disk")):
                auth.update_user(uid, password="newpass123")
            self.assertIsNone(auth.session_user(token))

    # ------------------------------------------------------------ 13. 全新库字段 / 路线空结果
    def test_sample_safety_columns_and_full_ui_create(self):
        import sqlite3

        con = sqlite3.connect(config.db_path())
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
        finally:
            con.close()
        expected = {
            "roles", "supplier", "batch", "expiry_date", "storage_cond",
            "opened_date", "stock_min", "hazard", "sds_url", "hazard_class",
            "control_type", "filing_no", "dual_lock",
        }
        self.assertTrue(expected <= cols, expected - cols)
        payload = {
            "name": "SafetyFull", "code": "SAFE-1", "supplier": "Acme",
            "batch": "B1", "expiry_date": "2030-01-01", "storage_cond": "2-8C",
            "opened_date": "2026-12-19", "stock_min": "10", "hazard": "GHS02",
            "sds_url": "https://example.test/sds", "hazard_class": "易燃",
            "control_type": "易制毒二类", "filing_no": "F-001", "dual_lock": 1,
        }
        r = self.client.post("/api/samples", json=payload)
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        rec = self.client.get(f"/api/samples/{sid}").json()["record"]
        self.assertEqual(rec["supplier"], "Acme")
        self.assertEqual(rec["dual_lock"], 1)

    def test_routes_empty_200_without_scheme(self):
        r = self.client.post("/api/reactions", json={"title": "NoScheme"})
        self.assertEqual(r.status_code, 200)
        rid = r.json()["id"]
        r = self.client.get(f"/api/routes/reaction/{rid}")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["node"])
        self.assertEqual(r.json()["upstream"], [])
        r = self.client.get(f"/api/routes/same-reaction/{rid}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["experiments"], [])

    def test_read_store_is_really_readonly_and_write_nesting_rejected(self):
        import sqlite3

        from app import service

        with service.open_store(write=False) as (st, _):
            self.assertTrue(st.readonly)
            with self.assertRaises(sqlite3.OperationalError):
                st.conn.execute("CREATE TABLE should_fail_readonly(x INTEGER)")
            with self.assertRaises(sqlite3.OperationalError):
                st.run("INSERT INTO meta(key, value) VALUES ('readonly_probe', 'x')")
            with self.assertRaises(service.HTTPException):
                with service.open_store():
                    pass
        with service.open_store() as (st, _):
            self.assertFalse(st.readonly)

    def test_store_uses_wal_and_normal_sync(self):
        from app import service

        with service.open_store() as (st, _):
            mode = str(st.one("PRAGMA journal_mode")[0]).lower()
            sync = int(st.one("PRAGMA synchronous")[0])
        self.assertEqual(mode, "wal")
        self.assertEqual(sync, 1)

    def test_create_template_uses_write_lock(self):
        from app import rtemplate_api

        calls = []
        orig = rtemplate_api.open_store

        def spy(*args, **kw):
            calls.append(kw.get("write", True))
            return orig(*args, **kw)

        with mock.patch.object(rtemplate_api, "open_store", side_effect=spy):
            r = self.client.post("/api/rtemplates", json={
                "name": "写锁模板", "conditions": "", "components": [], "blocks": []})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(calls, [True])

    def test_orphan_scan_ignores_windows_path_case(self):
        from app import service

        store_mod = service.src_import("store")
        tmp = Path(tempfile.mkdtemp(prefix="orphan-", dir=TMP))
        att = tmp / "attachments"
        att.mkdir()
        st = store_mod.Store(path=str(tmp / "eln.db"), attach_dir=str(att))
        try:
            f = att / "MyFile.png"
            f.write_bytes(b"x")
            reg = str(f).upper() if os.name == "nt" else str(f)
            st.link_attachment("sample", 1, reg, title="x")
            self.assertEqual(st.orphan_attachment_files(), [])
        finally:
            st.close()

    def test_cas_cache_lives_in_data_dir(self):
        from app import service

        caslookup = service.src_import("caslookup")
        cache_path = Path(caslookup._cache_path())
        self.assertEqual(str(cache_path), str(config.DATA_DIR / "cas_cache.json"))
        caslookup._cache = None
        caslookup._cache_mtime = None
        caslookup.remember("64-17-5", "CCO", "unit-test")
        self.assertTrue(cache_path.is_file())
        self.assertIn("64-17-5", json.loads(cache_path.read_text("utf-8")))


    def test_profile_cache_clean_keeps_login_and_caps_args(self):
        from app import profile_cache

        root = Path(tempfile.mkdtemp(prefix="profile-", dir=TMP))
        for d in ("Cache", "Code Cache", "GPUCache", "Crashpad",
                  "Network", "Local Storage", "IndexedDB"):
            (root / d).mkdir(parents=True)
        (root / "Cache" / "big.bin").write_bytes(b"x" * 4096)
        (root / "Code Cache" / "c.bin").write_bytes(b"y" * 2048)
        (root / "Network" / "Cookies").write_bytes(b"cookie-data")
        (root / "Local Storage" / "prefs").write_bytes(b"ls")
        (root / "IndexedDB" / "idb").write_bytes(b"idb")

        removed, freed = profile_cache.clean_profile(root, dry_run=True)
        self.assertEqual(removed, 3)                        # Cache/Code Cache/GPUCache
        self.assertEqual(freed, 6144)
        self.assertTrue((root / "Cache").exists())          # dry-run 不删

        removed, freed = profile_cache.clean_profile(root)
        self.assertEqual(removed, 3)
        self.assertGreaterEqual(freed, 6144)
        self.assertFalse((root / "Cache").exists())
        self.assertTrue((root / "Crashpad").exists())   # Crashpad 默认保留（可选项）
        # 登录态相关目录必须保留
        self.assertTrue((root / "Network" / "Cookies").is_file())
        self.assertTrue((root / "Local Storage" / "prefs").is_file())
        self.assertTrue((root / "IndexedDB" / "idb").is_file())

        args = profile_cache.webview_args(existing="", disable_gpu=True)
        self.assertIn("--disk-cache-size=67108864", args)
        self.assertIn("--media-cache-size=16777216", args)
        self.assertIn("--disable-gpu", args)
        again = profile_cache.webview_args(existing=args, disable_gpu=True)
        self.assertEqual(again, args)                      # 不重复追加
        gpu_on = profile_cache.webview_args(existing="--foo", disable_gpu=False)
        self.assertIn("--foo", gpu_on)
        self.assertNotIn("--disable-gpu", gpu_on)
        self.assertEqual(profile_cache.WEBVIEW_CACHE_LIMIT_MB, 64)
        # include_optional=True 才删 Service Worker / Crashpad
        removed2, _ = profile_cache.clean_profile(root, include_optional=True)
        self.assertEqual(removed2, 1)                    # 只剩 Crashpad（Service Worker 未建）
        self.assertFalse((root / "Crashpad").exists())


    # ------------------------------------------------------------ 11. 通用药剂库导入
    def _import_library(self, name: str, blob: bytes, **extra):
        return self.client.post("/api/import/library", json={
            "name": name,
            "b64": base64.b64encode(blob).decode("ascii"),
            **extra,
        })

    def test_library_import_csv_json_smi_sqlite_xlsx(self):
        from app.service import open_store

        # CSV：中文表头、规格拆 amount/unit、未识别列并入 note、坏 SMILES 保留原行
        csv_blob = (
            "名称,CAS,SMILES,规格,位置,来源块,分子量\n"
            "导入乙醇,64-17-5,CCO,500mL,柜A,清单1,\n"
            "坏结构,00-00-0,not_a_smiles,,柜B,清单2,\n"
        ).encode("utf-8")
        r = self._import_library("lib.csv", csv_blob)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual(j["format"], "csv")
        self.assertEqual((j["imported"], j["total"], j["structure_failed"]), (2, 2, 1))
        with open_store() as (st, _):
            row = dict(st.one("SELECT * FROM samples WHERE name=?", ("导入乙醇",)))
            bad = dict(st.one("SELECT * FROM samples WHERE name=?", ("坏结构",)))
        self.assertEqual(row["cas"], "64-17-5")
        self.assertEqual(row["smiles"], "CCO")
        self.assertTrue(row["molfile"])
        self.assertEqual(row["formula"], "C2H6O")
        self.assertAlmostEqual(row["mw"], 46.069, places=2)
        self.assertEqual(row["amount"], 500.0)
        self.assertEqual(row["unit"], "mL")
        self.assertEqual(row["location"], "柜A")
        self.assertIn("来源块：清单1", row["note"])
        self.assertEqual(bad["location"], "柜B")            # 坏 SMILES 也保留名称/位置
        self.assertEqual(bad["smiles"], "not_a_smiles")

        # SMI：每行 SMILES [名称]；无效 SMILES 跳过
        r = self._import_library("lib.smi",
                                 "CCN(CC)CC 三乙胺\n# 注释\nnot_a_smiles 坏\n".encode("utf-8"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["imported"], 1)
        self.assertEqual(r.json()["skipped"], 1)
        with open_store() as (st, _):
            smi = dict(st.one("SELECT * FROM samples WHERE name=?", ("三乙胺",)))
        self.assertEqual(smi["formula"], "C6H15N")

        # JSON：英文字段 + 安全/库存字段 + 双人双锁中文布尔
        js = [{"name": "JSON 丙酮", "smiles": "CC(C)=O", "supplier": "某试剂",
               "batch": "B001", "dual_lock": "是", "hazard": "易燃"}]
        r = self._import_library("lib.json", json.dumps(js, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["imported"], 1)
        with open_store() as (st, _):
            row = dict(st.one("SELECT * FROM samples WHERE name=?", ("JSON 丙酮",)))
        self.assertEqual(row["supplier"], "某试剂")
        self.assertEqual(row["batch"], "B001")
        self.assertEqual(row["dual_lock"], 1)
        self.assertTrue(row["molfile"])

        # SQLite：模拟 24_MedicineInventory 的「药品清单」表（含中文列）
        db_path = Path(tempfile.mkdtemp(prefix="lib-db-", dir=TMP)) / "medicine.db"
        conn = sqlite3.connect(db_path)
        conn.execute("CREATE TABLE 药品清单(id INTEGER PRIMARY KEY, CAS TEXT, 名称 TEXT,"
                     " 规格 TEXT, 位置 TEXT, 来源块 TEXT, SMILES TEXT, 分子式 TEXT,"
                     " 分子量 REAL, 结构来源 TEXT)")
        conn.execute("INSERT INTO 药品清单(CAS,名称,规格,位置,来源块,SMILES,结构来源)"
                     " VALUES('64-17-5','库乙醇','25g','.6-1-2','清单1','CCO','本地缓存')")
        conn.execute("INSERT INTO 药品清单(CAS,名称,规格,位置,来源块) "
                     "VALUES('8017-16-1','多聚磷酸','1000g','7-2-24','清单2')")
        conn.commit()
        conn.close()
        r = self._import_library("medicine.db", db_path.read_bytes())
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertEqual((j["format"], j["imported"]), ("sqlite", 2))
        with open_store() as (st, _):
            med = dict(st.one("SELECT * FROM samples WHERE name=?", ("库乙醇",)))
            poly = dict(st.one("SELECT * FROM samples WHERE name=?", ("多聚磷酸",)))
        self.assertEqual(med["cas"], "64-17-5")
        self.assertEqual(med["amount"], 25.0)
        self.assertEqual(med["unit"], "g")
        self.assertEqual(med["location"], ".6-1-2")
        self.assertIn("来源块：清单1", med["note"])
        self.assertIn("结构来源：本地缓存", med["note"])
        self.assertTrue(med["molfile"])
        self.assertIsNone(poly["smiles"])
        self.assertEqual(poly["amount"], 1000.0)

        # XLSX：第一张表，含中文表头
        import openpyxl

        xlsx_path = Path(tempfile.mkdtemp(prefix="lib-xlsx-", dir=TMP)) / "lib.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["名称", "CAS", "SMILES", "批号"])
        ws.append(["表格苯", "71-43-2", "c1ccccc1", "X1"])
        wb.save(xlsx_path)
        r = self._import_library("lib.xlsx", xlsx_path.read_bytes())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["format"], "xlsx")
        self.assertEqual(r.json()["imported"], 1)
        with open_store() as (st, _):
            row = dict(st.one("SELECT * FROM samples WHERE name=?", ("表格苯",)))
        self.assertEqual(row["formula"], "C6H6")
        self.assertEqual(row["batch"], "X1")

        # 不支持的格式 → 415
        r = self._import_library("evil.exe", b"MZ")
        self.assertEqual(r.status_code, 415)

        # 超过上限：patch LIBRARY_MAX_RECORDS 到小值，CSV 多行 → 400 截断提示
        from app import library_import
        with mock.patch.object(library_import, "LIBRARY_MAX_RECORDS", 2):
            many = ("名称,SMILES\n" + "\n".join(
                f"样品{i},CCO" for i in range(5))).encode("utf-8")
            r = self._import_library("many.csv", many)
        self.assertEqual(r.status_code, 400)
        self.assertIn("2", r.json()["detail"])
        self.assertIn("拆分", r.json()["detail"])

        # 损坏的 xlsx（坏 zip）→ 400 而非 500
        r = self._import_library("bad.xlsx", b"not a zip at all")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Excel", r.json()["detail"])

        # 损坏的 sqlite → 400 而非 500
        r = self._import_library("bad.db", b"this is not sqlite")
        self.assertEqual(r.status_code, 400)
        self.assertIn("SQLite", r.json()["detail"])
        # 文件大小上限（patch 常量，避免真造大文件）
        from app import library_import
        with mock.patch.object(library_import, "LIBRARY_MAX_BYTES", 16):
            r = self._import_library("big.csv", b"a" * 64)
        self.assertEqual(r.status_code, 413)


    # ------------------------------------------------------------ 12. >64MB 附件单次授权
    def test_large_attachment_requires_single_use_authorization(self):
        from app import write_api

        r = self.client.post("/api/samples", json={"name": "大附件测试"})
        sid = r.json()["id"]
        blob = b"x" * 40
        payload = {"owner_type": "sample", "owner_id": sid, "name": "big.bin",
                   "b64": base64.b64encode(blob).decode("ascii")}
        auth_body = {"owner_type": "sample", "owner_id": sid,
                     "name": "big.bin", "size": len(blob)}
        with mock.patch.object(write_api, "ATTACH_LIMIT_BYTES", 16), \
             mock.patch.object(write_api, "ATTACH_HARD_LIMIT_BYTES", 4096):
            # 超过阈值且无授权 → 413 并提示需要授权
            r = self.client.post("/api/attachments", json=payload)
            self.assertEqual(r.status_code, 413)
            self.assertIn("授权", r.json()["detail"])

            # 未超阈值申请授权 → 400
            r = self.client.post("/api/attachments/authorize",
                                 json={"owner_type": "sample", "owner_id": sid,
                                       "name": "small.bin", "size": 8})
            self.assertEqual(r.status_code, 400)
            # 超硬上限 → 413
            r = self.client.post("/api/attachments/authorize",
                                 json={"owner_type": "sample", "owner_id": sid,
                                       "name": "huge.bin", "size": 5000})
            self.assertEqual(r.status_code, 413)

            # 申请本次授权
            r = self.client.post("/api/attachments/authorize", json=auth_body)
            self.assertEqual(r.status_code, 200, r.text)
            token = r.json()["token"]
            self.assertTrue(token)

            # base64 旧接口的硬上限已收紧为 ATTACH_LIMIT_BYTES（16）：带 token 也不接受
            r = self.client.post("/api/attachments", json=dict(payload, auth_token=token))
            self.assertEqual(r.status_code, 413)

            # 授权与文件名不匹配 → 拒绝，且不消费 token
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "other.bin", "auth_token": token},
                files={"file": ("other.bin", blob, "application/octet-stream")})
            self.assertEqual(r.status_code, 413)

            # 正确使用（stream + 头部 token）→ 成功
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "big.bin", "auth_token": token},
                headers={"X-ELN-Upload-Token": token},
                files={"file": ("big.bin", blob, "application/octet-stream")})
            self.assertEqual(r.status_code, 200, r.text)

            # 同一个 token 再用 → 413（仅本次有效）
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "big.bin", "auth_token": token},
                files={"file": ("big.bin", blob, "application/octet-stream")})
            self.assertEqual(r.status_code, 413)

            # 可重复请求：重新授权后再传成功
            r = self.client.post("/api/attachments/authorize", json=auth_body)
            token2 = r.json()["token"]
            self.assertNotEqual(token2, token)
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "big.bin", "auth_token": token2},
                files={"file": ("big.bin", blob, "application/octet-stream")})
            self.assertEqual(r.status_code, 200, r.text)

            # 未超阈值直接上传（无需 token）
            small = dict(payload, name="small.bin",
                         b64=base64.b64encode(b"y" * 8).decode("ascii"))
            r = self.client.post("/api/attachments", json=small)
            self.assertEqual(r.status_code, 200, r.text)

            # 硬上限校验：真实 blob 超硬上限 → 413
            r = self.client.post("/api/attachments", json={
                "owner_type": "sample", "owner_id": sid, "name": "huge.bin",
                "b64": base64.b64encode(b"z" * 5000).decode("ascii")})
            self.assertEqual(r.status_code, 413)

            # 归属不存在 → 404（授权与上传都要校验）
            r = self.client.post("/api/attachments/authorize", json={
                "owner_type": "sample", "owner_id": 999999,
                "name": "big.bin", "size": 40})
            self.assertEqual(r.status_code, 404)
            r = self.client.post("/api/attachments", json={
                "owner_type": "sample", "owner_id": 999999, "name": "x.bin",
                "b64": base64.b64encode(b"y" * 8).decode("ascii")})
            self.assertEqual(r.status_code, 404)

            # 已签名记录的归属：签发授权也要拒绝（423）
            config.set_sign_pw("longpassword", "")
            r = self.client.post("/api/samples", json={"name": "签名样本"})
            sid2 = r.json()["id"]
            r = self.client.post("/api/sign",
                                 json={"kind": "sample", "id": sid2,
                                       "archive_pw": "longpassword"})
            self.assertEqual(r.status_code, 200)
            r = self.client.post("/api/attachments/authorize", json={
                "owner_type": "sample", "owner_id": sid2,
                "name": "big.bin", "size": 40})
            self.assertEqual(r.status_code, 423)

    def test_attachment_stream_endpoint(self):
        from app import body_limit, write_api

        r = self.client.post("/api/samples", json={"name": "流式样本"})
        sid = r.json()["id"]
        # 前置请求体限制：multipart 整体 Content-Length 超限且没带 token 头时，
        # 中间件在解析表单前直接 413（证明不是等端点读完才拒绝）。
        with mock.patch.object(write_api, "ATTACH_LIMIT_BYTES", 16), \
             mock.patch.object(write_api, "ATTACH_HARD_LIMIT_BYTES", 4096), \
             mock.patch.object(body_limit, "MULTIPART_OVERHEAD_BYTES", 0):
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "pre.txt"},
                files={"file": ("pre.txt", b"hello", "text/plain")})
            self.assertEqual(r.status_code, 413)
        with mock.patch.object(write_api, "ATTACH_LIMIT_BYTES", 16), \
             mock.patch.object(write_api, "ATTACH_HARD_LIMIT_BYTES", 4096):
            # 小文件走流式（multipart），免授权
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "small.txt"},
                files={"file": ("small.txt", b"hello", "text/plain")})
            self.assertEqual(r.status_code, 200, r.text)
            aid = r.json()["id"]
            self.assertTrue(aid)

            # 大文件（>16 阈值）无 token → 413
            big = b"x" * 40
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "big.bin"},
                files={"file": ("big.bin", big, "application/octet-stream")})
            self.assertEqual(r.status_code, 413)

            # 授权后流式上传成功
            r = self.client.post("/api/attachments/authorize", json={
                "owner_type": "sample", "owner_id": sid,
                "name": "big.bin", "size": len(big)})
            token = r.json()["token"]
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "big.bin", "auth_token": token},
                files={"file": ("big.bin", big, "application/octet-stream")})
            self.assertEqual(r.status_code, 200, r.text)

            # 超过硬上限：边读边写，写入超限即 413
            huge = b"y" * 5000
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid),
                      "name": "huge.bin"},
                files={"file": ("huge.bin", huge, "application/octet-stream")})
            self.assertEqual(r.status_code, 413)

            # 归属不存在 → 404
            r = self.client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": "999999",
                      "name": "x.txt"},
                files={"file": ("x.txt", b"hi", "text/plain")})
            self.assertEqual(r.status_code, 404)

    def test_body_limit_covers_sdf_before_parse(self):
        from app import body_limit, features_api
        with mock.patch.object(features_api, "SDF_MAX_BYTES", 16), \
             mock.patch.object(body_limit, "BASE64_OVERHEAD_BYTES", 0):
            r = self.client.post("/api/import/sdf", json={
                "name": "x.sdf",
                "b64": base64.b64encode(b"x" * 17).decode("ascii")})
            self.assertEqual(r.status_code, 413)
            self.assertIn("SDF", r.json().get("detail", ""))

    def test_components_from_scheme_full_behavior(self):
        def new_reaction(title="scheme-test"):
            r = self.client.post("/api/reactions", json={"title": title})
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()["id"]

        def components(rid):
            r = self.client.get(f"/api/reactions/{rid}")
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()["comps"]

        # 不存在的反应 -> 404，而不是外键异常 500
        r = self.client.post("/api/reactions/99999999/components/from-scheme",
                             json={"smiles": "CCO>>CC=O"})
        self.assertEqual(r.status_code, 404)

        # 同一分子出现两次 -> 按次数建两条；重复调用幂等
        rid = new_reaction("scheme-dup")
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO.CCO>>CCC"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["added"], 3)
        comps = components(rid)
        self.assertEqual(sum(1 for c in comps if c["role"] == "反应物"), 2)
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO.CCO>>CCC"})
        self.assertEqual(r.json()["added"], 0)
        self.assertEqual(r.json()["removed"], 0)
        self.assertEqual(len(components(rid)), 3)
        # 修改反应式：过期自动产物/重复自动反应物会被清理
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO>>CCC"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["removed"], 1)
        comps = components(rid)
        self.assertEqual(len(comps), 2)
        self.assertEqual(sum(1 for c in comps if c["role"] == "反应物"), 1)

        # 带试剂的三段式 A>agents>B
        rid = new_reaction("scheme-agents")
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO>[Pd]>CC=O"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["added"], 3)
        roles = sorted(c["role"] for c in components(rid))
        self.assertEqual(roles, sorted(["反应物", "试剂", "产物"]))

        # 无法解析的片段不再静默丢弃：返回 invalid/warnings，合法片段仍处理
        rid = new_reaction("scheme-invalid")
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO.xyz>>CC=O"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["invalid"], ["xyz"])
        self.assertTrue(r.json().get("warnings"))
        self.assertEqual(r.json()["added"], 2)
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "xyz>>abc"})
        self.assertEqual(r.status_code, 400)

        # 手动关联药剂的已有组分参与规范化去重
        s = self.client.post("/api/samples", json={"name": "乙醇", "smiles": "CCO"})
        self.assertEqual(s.status_code, 200, s.text)
        sid = s.json()["id"]
        rid = new_reaction("scheme-linked-sample")
        r = self.client.post(f"/api/reactions/{rid}/components",
                             json={"role": "反应物", "sample_id": sid})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO>>CC=O"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["added"], 1)      # 只补产物，不再重复加乙醇
        comps = components(rid)
        self.assertEqual(len(comps), 2)
        self.assertEqual(sum(1 for c in comps if c["sample_id"] == sid), 1)

        # 手动修改过的自动组分转为手动，后续同步反应式时保留
        rid = new_reaction("scheme-manual-edit")
        self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                         json={"smiles": "CCO>>CC=O"})
        comps = components(rid)
        manual = next(c for c in comps if c["role"] == "产物")
        r = self.client.patch(f"/api/components/{manual['id']}",
                              json={"equivalents": 1.25})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": "CCO>>CCC"})
        self.assertEqual(r.status_code, 200, r.text)
        comps = components(rid)
        labels = sorted(c["label"] for c in comps)
        self.assertIn("CC=O", labels)               # 已手动改过的旧产物保留
        self.assertIn("CCC", labels)

    def test_clean_profile_cache_matches_only_target_profile_path(self):
        spec = importlib.util.spec_from_file_location(
            "clean_profile_cache_t", ROOT / "tools" / "clean_profile_cache.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        profiles = [Path(r"C:\data\webview-profile"), Path(r"C:\data\edge-profile")]
        procs = [
            {"Name": "msedge.exe", "ProcessId": 1,
             "CommandLine": r'"msedge.exe" --user-data-dir=C:\data\edge-profile'},
            {"Name": "msedge.exe", "ProcessId": 2,
             "CommandLine": r'"msedge.exe" --user-data-dir=C:\data\other-profile'},
            {"Name": "python.exe", "ProcessId": 3,
             "CommandLine": r"python tools\clean_profile_cache.py"},
            {"Name": "pythonw.exe", "ProcessId": 4,
             "CommandLine": r"pythonw backend\shell.py"},
            {"Name": "ELN2.exe", "ProcessId": 5, "CommandLine": "ELN2.exe --browser"},
            {"Name": "ELN2.exe", "ProcessId": 6, "CommandLine": "ELN2.exe"},
        ]
        got = mod._matching_processes(procs, profiles)
        joined = "\n".join(got)
        self.assertIn("PID 1", joined)
        self.assertIn("PID 4", joined)
        self.assertIn("PID 6", joined)
        self.assertNotIn("PID 2", joined)
        self.assertNotIn("PID 3", joined)
        self.assertNotIn("PID 5", joined)

    def test_routes_cache_invalidates_same_minute_edit(self):
        """同一分钟内修改标题/反应式后，routes / same-reaction 缓存必须立即失效。"""
        r = self.client.post("/api/reactions",
                             json={"title": "CacheA", "yield_pct": 10})
        self.assertEqual(r.status_code, 200, r.text)
        rid = r.json()["id"]
        r = self.client.post("/api/drawings", json={
            "owner_type": "reaction", "owner_id": rid, "title": "scheme",
            "kind": "scheme", "data": "CCO>>CC=O", "smiles": "CCO>>CC=O"})
        self.assertEqual(r.status_code, 200, r.text)
        did = r.json()["id"]

        r = self.client.get("/api/routes")
        self.assertEqual(r.status_code, 200, r.text)
        node = next(n for n in r.json()["nodes"] if n["id"] == rid)
        self.assertEqual(node["title"], "CacheA")
        before_canon = self.client.get(
            f"/api/routes/same-reaction/{rid}").json()["canonical"]

        # 不等待分钟翻转，立刻改标题：旧实现的 (行数, MAX(updated)) 键不会变化
        r = self.client.patch(f"/api/reactions/{rid}", json={"title": "CacheB"})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.get("/api/routes")
        node = next(n for n in r.json()["nodes"] if n["id"] == rid)
        self.assertEqual(node["title"], "CacheB")
        r = self.client.get(f"/api/routes/same-reaction/{rid}")
        exp = next(x for x in r.json()["experiments"] if x["id"] == rid)
        self.assertEqual(exp["title"], "CacheB")
        self.assertEqual(r.json()["canonical"], before_canon)

        # 同一分钟改绘图反应式：same-reaction / search 的指纹缓存也要失效
        r = self.client.patch(f"/api/drawings/{did}", json={
            "data": "CCO>>CCC", "smiles": "CCO>>CCC"})
        self.assertEqual(r.status_code, 200, r.text)
        after_canon = self.client.get(
            f"/api/routes/same-reaction/{rid}").json()["canonical"]
        self.assertNotEqual(after_canon, before_canon)
        self.assertIn("CCC", after_canon)
    def test_tag_filter_special_chars_repeated_params_and_catalog(self):
        """标签筛选用 JSON1 精确比较：引号/反斜杠/逗号/%/_ 都能筛到；重复参数为 OR。"""
        tags = [
            {"name": "普通", "color": "#ef4444"},
            {"name": 'a"b', "color": "#22c55e"},
            {"name": "a\\b", "color": "#3b82f6"},
            {"name": "a,b", "color": "#a855f7"},
            {"name": "100%_test", "color": "#f97316"},
        ]
        r = self.client.post("/api/samples", json={"name": "TagSpecial", "smiles": "CCO"})
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        r = self.client.patch(f"/api/samples/{sid}", json={"tags": tags})
        self.assertEqual(r.status_code, 200, r.text)
        for name in ("普通", 'a"b', "a\\b", "a,b", "100%_test"):
            r = self.client.get("/api/samples", params=[("tags", name)])
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn(sid, [x["id"] for x in r.json()], f"tag {name!r} 没筛到")

        # OR 语义：重复 tags 参数 + 另一个样品另一标签
        r = self.client.post("/api/samples", json={"name": "TagOther", "smiles": "CCN"})
        other = r.json()["id"]
        self.client.patch(f"/api/samples/{other}",
                          json={"tags": [{"name": "TagOtherOnly", "color": "#64748b"}]})
        r = self.client.get("/api/samples", params=[("tags", 'a"b'),
                                                    ("tags", "TagOtherOnly")])
        ids = [x["id"] for x in r.json()]
        self.assertIn(sid, ids)
        self.assertIn(other, ids)

        # 标签目录独立于筛选结果
        r = self.client.get("/api/tags")
        self.assertEqual(r.status_code, 200, r.text)
        names = {t["name"] for t in r.json()["samples"]}
        self.assertTrue({"普通", 'a"b', "a\\b", "a,b", "100%_test",
                         "TagOtherOnly"} <= names)


if __name__ == "__main__":
    unittest.main(verbosity=2)
