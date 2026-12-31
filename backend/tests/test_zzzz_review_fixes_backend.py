# -*- coding: utf-8 -*-
"""回归：2026-12-27 后端审查修复（H2/M8/H3/L6/L7/L8/L9/M7）。

全部在临时目录里运行；单独运行本文件时也会把 ELN_DATA/ELN_DB 指向
临时目录，绝不触碰正式 data/eln.db。
"""
from __future__ import annotations

import base64
import json
import math
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from _eln_tmp import track_temp

ROOT = Path(__file__).resolve().parents[2]
_review_tmp = os.environ.get("ELN_REVIEW_TMP")
TMP_BASE = (Path(_review_tmp) if _review_tmp
            else Path(tempfile.gettempdir()) / "eln2_review_tmp2")
TMP_BASE.mkdir(parents=True, exist_ok=True)
if not _review_tmp:
    track_temp(TMP_BASE)             # 退出时兜底清理固定测试根目录

if not os.environ.get("ELN_DB"):
    _BOOT = Path(tempfile.mkdtemp(prefix="eln2-review-boot-", dir=str(TMP_BASE)))
    os.environ["ELN_DATA"] = str(_BOOT / "data")
    os.environ["ELN_DB"] = str(_BOOT / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    os.environ.pop("ELN_SIGN_PW", None)

if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import Response  # noqa: E402

from app import (auth, auth_api, auth_session, backup_api, config,  # noqa: E402
                 service, write_attachments)
from app.attachment_paths import resolve_attachment_path  # noqa: E402
from app.main import app  # noqa: E402
import app.main as main_mod  # noqa: E402


@contextmanager
def isolated_env(*, auth_enabled: bool = False):
    """独立 data/DB/accounts/sessions/backup 根，避免影响其他测试模块。"""
    tmp = Path(tempfile.mkdtemp(prefix="eln2-review-", dir=str(TMP_BASE)))
    track_temp(tmp)
    data = tmp / "data"
    data.mkdir(parents=True)
    root_db = data / "eln.db"
    old_env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH")}
    os.environ["ELN_DB"] = str(root_db)
    os.environ["ELN_DATA"] = str(data)
    os.environ["ELN_AUTH"] = "1" if auth_enabled else "0"
    sessions_file = data / "sessions.json"
    patches = [
        mock.patch.object(backup_api, "DATA_DIR", data),
        mock.patch.object(backup_api, "BACKUP_ROOT", tmp / "user_backups"),
        mock.patch.object(auth, "DATA_DIR", data),
        mock.patch.object(auth, "LEGACY_DB", root_db),
        mock.patch.object(auth, "ACCOUNTS", data / "accounts.json"),
        mock.patch.object(auth, "USERS_DIR", data / "users"),
        mock.patch.object(auth, "RECOVERY_DIR", data / "recovery"),
        mock.patch.object(auth, "SESSIONS_FILE", sessions_file),
        mock.patch.object(auth_session, "SESSIONS_FILE", sessions_file),
        mock.patch.object(config, "SETTINGS_FILE", data / "settings.json"),
    ]
    for p in patches:
        p.start()
    auth._accounts_cache.update(sig=None, data={"users": []}, migrated=False)
    auth._sessions.clear()
    auth.invalidate_usage_cache()
    auth_api._FAILS.clear()
    write_attachments._UPLOAD_AUTHS.clear()
    config._settings_cache["mtime"] = None
    try:
        yield {"tmp": tmp, "data": data, "root_db": root_db}
    finally:
        for p in reversed(patches):
            p.stop()
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        auth._accounts_cache.update(sig=None, data={"users": []}, migrated=False)
        auth._sessions.clear()
        auth.invalidate_usage_cache()
        auth_api._FAILS.clear()
        write_attachments._UPLOAD_AUTHS.clear()
        config._settings_cache["mtime"] = None
        shutil.rmtree(tmp, ignore_errors=True)


def ensure_db_at(path: Path) -> None:
    token = config.set_db_override(path)
    try:
        config.ensure_db()
    finally:
        config.reset_db_override(token)


def local_request() -> Request:
    """模拟 TestClient 的本地 POST 请求（peer=testclient，Host=testserver）。"""
    return Request({
        "type": "http", "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": "/api/auth/register",
        "raw_path": b"/api/auth/register", "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("testclient", 12345), "server": ("testserver", 80),
        "root_path": "",
    })


class BackupAttachmentLayoutTests(unittest.TestCase):
    def _two_admins(self, env):
        admin = auth.create_user("rootadm", "password123", role=auth.ROLE_ADMIN)
        sub = auth.create_user("subadm", "password123")
        auth.update_user(sub["id"], role=auth.ROLE_ADMIN)
        root_db = auth.user_db(admin["id"])
        sub_db = auth.user_db(sub["id"])
        ensure_db_at(root_db)
        ensure_db_at(sub_db)
        root_att = Path(root_db).parent / "attachments"
        sub_att = Path(sub_db).parent / "attachments"
        root_att.mkdir(parents=True, exist_ok=True)
        sub_att.mkdir(parents=True, exist_ok=True)
        (root_att / "root.txt").write_text("ROOT-ORIG", encoding="utf-8")
        (sub_att / "sub.txt").write_text("SUB-ORIG", encoding="utf-8")
        return admin, sub, root_db, sub_db, root_att, sub_att

    def _snapshot_as(self, db_path: Path):
        token = config.set_db_override(db_path)
        try:
            return backup_api._snapshot_current()
        finally:
            config.reset_db_override(token)

    def _restore_as(self, db_path: Path, name: str):
        token = config.set_db_override(db_path)
        try:
            with mock.patch.object(backup_api, "_require_admin", return_value=None):
                return backup_api.restore_user_data(
                    None, backup_api.RestoreIn(name=name))
        finally:
            config.reset_db_override(token)

    def test_promoted_subadmin_backup_restore_keeps_both_attachments(self):
        with isolated_env(auth_enabled=True) as env:
            admin, sub, root_db, sub_db, root_att, sub_att = self._two_admins(env)
            # 由被提升的子管理员执行备份：顶层必须是根附件，不能漏掉主管理员
            bdir, _ = self._snapshot_as(sub_db)
            manifest = json.loads((bdir / "manifest.json").read_text("utf-8"))
            self.assertEqual(manifest.get("attachments_layout"), "root-users-v2")
            self.assertEqual(
                (bdir / "attachments" / "root.txt").read_text("utf-8"),
                "ROOT-ORIG")
            self.assertEqual(
                (bdir / "users" / sub["id"] / "attachments" / "sub.txt")
                .read_text("utf-8"), "SUB-ORIG")

            # 备份后双方都改动并新增文件，恢复应精确回到备份时点且不串户
            (root_att / "root.txt").write_text("ROOT-MUTATED", "utf-8")
            (root_att / "root-extra.txt").write_text("X", "utf-8")
            (sub_att / "sub.txt").write_text("SUB-MUTATED", "utf-8")
            (sub_att / "sub-extra.txt").write_text("X", "utf-8")

            res = self._restore_as(sub_db, bdir.name)
            self.assertTrue(res["ok"])
            self.assertEqual((root_att / "root.txt").read_text("utf-8"),
                             "ROOT-ORIG")
            self.assertEqual((sub_att / "sub.txt").read_text("utf-8"),
                             "SUB-ORIG")
            self.assertFalse((root_att / "root-extra.txt").exists())
            self.assertFalse((sub_att / "sub-extra.txt").exists())
            # 清理自动预备份，避免后续断言看到多余目录
            shutil.rmtree(Path(res["auto_backup"]).parent
                          / res["auto_backup"], ignore_errors=True)

    def test_legacy_subadmin_backup_does_not_overwrite_root_attachments(self):
        """旧版（manifest 无 attachments_layout）子管理员备份：顶层其实是子账户附件。"""
        with isolated_env(auth_enabled=True) as env:
            admin, sub, root_db, sub_db, root_att, sub_att = self._two_admins(env)
            bdir, _ = self._snapshot_as(sub_db)
            mf_path = bdir / "manifest.json"
            mf = json.loads(mf_path.read_text("utf-8"))
            for k in ("attachments_layout", "root_attach_dir", "root_admin_uid"):
                mf.pop(k, None)
            mf["attach_dir"] = str(sub_att)
            mf["db_path"] = str(sub_db)
            mf_path.write_text(json.dumps(mf, ensure_ascii=False), "utf-8")
            # 模拟旧备份：顶层 attachments 是子管理员附件，根附件没有入包
            shutil.rmtree(bdir / "attachments", ignore_errors=True)
            shutil.copytree(sub_att, bdir / "attachments")
            (root_att / "root.txt").write_text("ROOT-KEEP", "utf-8")
            (sub_att / "sub.txt").write_text("SUB-MUTATED", "utf-8")

            self._restore_as(root_db, bdir.name)
            self.assertEqual((root_att / "root.txt").read_text("utf-8"),
                             "ROOT-KEEP")
            self.assertEqual((sub_att / "sub.txt").read_text("utf-8"),
                             "SUB-ORIG")

    def test_legacy_root_backup_still_restores_root_attachments(self):
        with isolated_env(auth_enabled=True) as env:
            admin, sub, root_db, sub_db, root_att, sub_att = self._two_admins(env)
            bdir, _ = self._snapshot_as(root_db)
            mf_path = bdir / "manifest.json"
            mf = json.loads(mf_path.read_text("utf-8"))
            for k in ("attachments_layout", "root_attach_dir", "root_admin_uid"):
                mf.pop(k, None)
            mf["attach_dir"] = str(root_att)
            mf["db_path"] = str(root_db)
            mf_path.write_text(json.dumps(mf, ensure_ascii=False), "utf-8")
            (root_att / "root.txt").write_text("ROOT-MUTATED", "utf-8")
            self._restore_as(sub_db, bdir.name)
            self.assertEqual((root_att / "root.txt").read_text("utf-8"),
                             "ROOT-ORIG")


class RestoreAtomicityTests(unittest.TestCase):
    def test_failed_restore_rolls_back_under_same_lock_and_keeps_later_write(self):
        with isolated_env(auth_enabled=False) as env:
            ensure_db_at(env["root_db"])
            with service.open_store() as (st, _):
                st.add_sample(name="BEFORE")
            bdir, _ = backup_api._snapshot_current()
            orig_apply = backup_api._apply_backup
            started, release = threading.Event(), threading.Event()
            writer_done = {"ok": False}
            result: dict = {}

            def fake_apply(src_path, live=None):
                if Path(src_path).name == bdir.name:
                    started.set()
                    release.wait(5)
                    raise RuntimeError("injected apply failure")
                return orig_apply(src_path, live=live)

            def restore_worker():
                try:
                    with mock.patch.object(backup_api, "_require_admin",
                                           return_value=None), \
                         mock.patch.object(backup_api, "_apply_backup",
                                           side_effect=fake_apply):
                        backup_api.restore_user_data(
                            None, backup_api.RestoreIn(name=bdir.name))
                    result["status"] = "ok"
                except HTTPException as exc:
                    result["status"] = exc.status_code
                    result["detail"] = exc.detail
                except Exception as exc:              # noqa: BLE001
                    result["status"] = type(exc).__name__
                    result["detail"] = str(exc)

            def writer():
                with service.open_store() as (st, _):
                    st.add_sample(name="AFTER-SNAPSHOT")
                writer_done["ok"] = True

            rt = threading.Thread(target=restore_worker)
            rt.start()
            self.assertTrue(started.wait(5), "restore never entered _apply_backup")
            wt = threading.Thread(target=writer)
            wt.start()
            # 旧实现里，快照与应用恢复之间没持锁：writer 此时会先提交并被回滚抹掉。
            time.sleep(0.3)
            self.assertFalse(writer_done["ok"],
                             "writer committed while restore should hold the write lock")
            release.set()
            rt.join(15)
            wt.join(15)
            self.assertFalse(rt.is_alive())
            self.assertFalse(wt.is_alive())
            self.assertEqual(result.get("status"), 500, result)
            self.assertIn("已自动回滚", str(result.get("detail", "")))
            with service.open_store() as (st, _):
                names = {r["name"] for r in st.samples()}
            self.assertIn("BEFORE", names)
            self.assertIn("AFTER-SNAPSHOT", names)


class ProxyHeaderTests(unittest.TestCase):
    def test_forwarded_headers_never_count_as_local(self):
        client = TestClient(app)
        with mock.patch.object(main_mod, "auth_on", return_value=False), \
             mock.patch.object(auth_api, "auth_on", return_value=False):
            r = client.get("/api/auth/status",
                           headers={"X-Forwarded-For": "127.0.0.1"})
            self.assertEqual(r.status_code, 403)
            r = client.get("/api/auth/status")
            self.assertEqual(r.status_code, 200)
        with mock.patch.object(main_mod, "auth_on", return_value=True):
            # 认证模式下 /api/auth/recover 绕过 auth_guard，但端点仍须拒绝转发头。
            for headers in (
                {"X-Forwarded-For": "127.0.0.1", "X-ELN-Recover": "1"},
                {"Forwarded": "for=127.0.0.1", "X-ELN-Recover": "1"},
            ):
                r = client.post("/api/auth/recover", headers=headers)
                self.assertEqual(r.status_code, 403)

    def test_uvicorn_configs_disable_proxy_headers(self):
        for rel in ("backend/web.py", "backend/app/webapi.py", "backend/shell.py"):
            text = (ROOT / rel).read_text("utf-8")
            self.assertIn("proxy_headers=False", text, rel)


class AttachmentPathBoundaryTests(unittest.TestCase):
    def _within(self, p: Path, base: Path) -> bool:
        try:
            p.resolve().relative_to(base.resolve())
            return True
        except ValueError:
            return False

    def test_resolver_stays_inside_and_maps_legacy_absolute(self):
        tmp = Path(tempfile.mkdtemp(prefix="eln2-attpath-", dir=str(TMP_BASE)))
        try:
            base = tmp / "attachments"
            base.mkdir()
            secret = tmp / "secret.txt"
            secret.write_text("SECRET", "utf-8")
            (base / "ok.txt").write_text("OK", "utf-8")
            old = tmp / "old" / "attachments" / "legacy.txt"
            old.parent.mkdir(parents=True)
            old.write_text("OLD", "utf-8")
            (base / "legacy.txt").write_text("MAPPED", "utf-8")

            for raw in ("../secret.txt", str(secret), "sub/../../secret.txt"):
                p = resolve_attachment_path(raw, base)
                self.assertTrue(self._within(p, base), (raw, p))
                self.assertNotEqual(p.resolve(), secret.resolve())
                self.assertFalse(p.is_file())
            p = resolve_attachment_path(str(old), base)
            self.assertTrue(self._within(p, base))
            self.assertEqual(p, base / "legacy.txt")
            self.assertEqual(p.read_text("utf-8"), "MAPPED")
            self.assertTrue(self._within(resolve_attachment_path("ok.txt", base), base))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_attachment_api_never_serves_outside_root(self):
        with isolated_env(auth_enabled=False) as env:
            ensure_db_at(env["root_db"])
            data = env["data"]
            base = data / "attachments"
            base.mkdir(parents=True, exist_ok=True)
            outside_rel = data / "outside.txt"
            outside_rel.write_text("OUTSIDE-REL", "utf-8")
            outside_abs = env["tmp"] / "outside-abs.txt"
            outside_abs.write_text("OUTSIDE-ABS", "utf-8")
            (base / "ok.txt").write_text("IN-ROOT", "utf-8")
            old = env["tmp"] / "old" / "attachments" / "legacy.txt"
            old.parent.mkdir(parents=True)
            old.write_text("OLD", "utf-8")
            (base / "legacy.txt").write_text("MAPPED", "utf-8")
            con = sqlite3.connect(env["root_db"])
            try:
                ids = {}
                for key, raw in (
                    ("rel", "../outside.txt"),
                    ("abs", str(outside_abs)),
                    ("legacy", str(old)),
                    ("ok", "ok.txt"),
                ):
                    cur = con.execute(
                        "INSERT INTO attachments(owner_type, owner_id, kind, title, path)"
                        " VALUES ('reaction', 1, 'x', ?, ?)", (key, raw))
                    ids[key] = cur.lastrowid
                con.commit()
            finally:
                con.close()
            client = TestClient(app)
            self.assertEqual(client.get(f"/api/attachment/{ids['rel']}").status_code, 410)
            self.assertEqual(client.get(f"/api/attachment/{ids['abs']}").status_code, 410)
            r = client.get(f"/api/attachment/{ids['legacy']}")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.content, b"MAPPED")
            r = client.get(f"/api/attachment/{ids['ok']}")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.content, b"IN-ROOT")


class OrphanCleanupTests(unittest.TestCase):
    def test_cleanup_checks_paths_before_getsize_and_counts_only_removed(self):
        with isolated_env(auth_enabled=False) as env:
            ensure_db_at(env["root_db"])
            base = env["data"] / "attachments"
            base.mkdir(parents=True, exist_ok=True)
            registered = base / "registered.bin"
            registered.write_bytes(b"REG")
            orphan = base / "orphan.bin"
            orphan.write_bytes(b"O" * 4321)
            outside = env["tmp"] / "outside.bin"
            outside.write_bytes(b"OUT" * 100)
            unc = r"\\127.0.0.1\eln-should-not-touch\probe.bin"
            with service.open_store() as (st, _):
                sid = st.add_sample(name="orphan-owner")
                st.link_attachment("sample", sid, "registered.bin", title="reg")

            orig_getsize = os.path.getsize

            def guarded(path):
                if str(path) in {str(outside), unc}:
                    raise AssertionError(f"getsize called on user path: {path}")
                return orig_getsize(path)

            with mock.patch("os.path.getsize", side_effect=guarded):
                r = TestClient(app).post(
                    "/api/attachments/orphans/cleanup",
                    json={"paths": [str(outside), unc, str(orphan), str(registered)]})
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertEqual(body["removed"], 1)
            self.assertEqual(body["freed_bytes"], 4321)
            self.assertFalse(orphan.exists())
            self.assertTrue(registered.exists())
            self.assertTrue(outside.exists())


class RateLimitAndNameTests(unittest.TestCase):
    def test_login_rate_limit_key_is_fixed_length_hash(self):
        with isolated_env(auth_enabled=True):
            auth_api._FAILS.clear()
            long_name = "U" * 100000
            r = TestClient(app).post(
                "/api/auth/login",
                json={"name": long_name, "password": "wrong-password"})
            self.assertEqual(r.status_code, 401)
            self.assertEqual(len(auth_api._FAILS), 1)
            key = next(iter(auth_api._FAILS))
            self.assertEqual(len(key), 64)
            self.assertNotIn("UUUU", key)

    def test_attachment_names_are_length_limited(self):
        with isolated_env(auth_enabled=False) as env:
            ensure_db_at(env["root_db"])
            with service.open_store() as (st, _):
                sid = st.add_sample(name="name-owner")
            long_name = "a" * 256
            with self.assertRaises(ValidationError):
                write_attachments.AttachAuthorizeIn(
                    owner_type="sample", owner_id=sid, name=long_name, size=65 * 1024 * 1024)
            with self.assertRaises(ValidationError):
                write_attachments.AttachIn(
                    owner_type="sample", owner_id=sid, name=long_name, b64="eA==")
            client = TestClient(app)
            r = client.post(
                "/api/attachments/stream",
                data={"owner_type": "sample", "owner_id": str(sid), "name": long_name},
                files={"file": ("a.bin", b"x", "application/octet-stream")})
            self.assertEqual(r.status_code, 400)


class FirstAdminRegistrationRaceTests(unittest.TestCase):
    def test_concurrent_register_only_creates_one_admin(self):
        with isolated_env(auth_enabled=True):
            barrier = threading.Barrier(2)
            results = []
            lock = threading.Lock()

            def worker(name: str):
                try:
                    barrier.wait()
                    resp = Response()
                    out = auth_api.register(
                        auth_api.Credentials(name=name, password="password123"),
                        resp, local_request())
                    with lock:
                        results.append(("ok", name, out))
                except HTTPException as exc:
                    with lock:
                        results.append(("err", name, exc.status_code))
                except Exception as exc:              # noqa: BLE001
                    with lock:
                        results.append(("exc", name, repr(exc)))

            ts = [threading.Thread(target=worker, args=(n,))
                  for n in ("race-alpha", "race-beta")]
            for t in ts:
                t.start()
            for t in ts:
                t.join(15)
            self.assertEqual([x[0] for x in results].count("ok"), 1, results)
            self.assertEqual([x[0] for x in results].count("err"), 1, results)
            self.assertEqual([x[2] for x in results if x[0] == "err"], [403], results)
            users = auth.list_users()
            self.assertEqual(len(users), 1)
            self.assertEqual(users[0]["role"], auth.ROLE_ADMIN)
            self.assertIn(users[0]["name"], ("race-alpha", "race-beta"))


class QuotaTests(unittest.TestCase):
    def _admin_and_sample(self, env):
        admin = auth.create_user("quota-admin", "password123", role=auth.ROLE_ADMIN)
        ensure_db_at(env["root_db"])
        with service.open_store() as (st, _):
            sid = st.add_sample(name="quota-owner")
        return admin, sid

    def test_usage_counts_orphan_until_physical_cleanup(self):
        with isolated_env(auth_enabled=True) as env:
            admin, sid = self._admin_and_sample(env)
            f = env["data"] / "attachments" / "orphan-big.bin"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x" * (512 * 1024))
            with service.open_store() as (st, _):
                aid = st.link_attachment("sample", sid, str(f), title="big")
            auth.invalidate_usage_cache(admin["id"])
            used1 = auth.usage_mb(admin["id"])
            with service.open_store() as (st, _):
                st.delete_attachment(aid)
            used2 = auth.usage_mb(admin["id"])
            self.assertAlmostEqual(used1, used2, delta=0.05,
                                   msg="删登记不得释放配额（物理文件仍在）")
            with service.open_store() as (st, _):
                self.assertEqual(st.purge_orphan_files([str(f)]), 1)
            used3 = auth.usage_mb(admin["id"])
            self.assertGreater(used1 - used3, 0.4)
            self.assertFalse(f.exists())

    def test_streamed_upload_final_quota_check_is_atomic(self):
        with isolated_env(auth_enabled=True) as env:
            admin, sid = self._admin_and_sample(env)
            used = auth.usage_mb(admin["id"])
            quota = math.ceil(used) + 1
            auth.set_quota(admin["id"], quota)
            capacity = quota - auth.usage_mb(admin["id"])
            size = max(1, int(capacity * 0.8 * 1024 * 1024))
            src = env["tmp"] / "payload.bin"
            src.write_bytes(b"x" * size)
            public = auth.get_user(admin["id"])
            barrier = threading.Barrier(2)
            results = []
            lock = threading.Lock()

            def worker(i: int):
                token = auth.set_current(public)
                try:
                    barrier.wait()
                    aid = write_attachments._import_streamed_attachment(
                        str(src), "sample", sid, "文件", f"concurrent-{i}.bin", size)
                    with lock:
                        results.append(("ok", aid))
                except HTTPException as exc:
                    with lock:
                        results.append(("err", exc.status_code))
                finally:
                    auth.reset_current(token)

            ts = [threading.Thread(target=worker, args=(i,)) for i in (1, 2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(20)
            self.assertEqual([x[0] for x in results].count("ok"), 1, results)
            self.assertEqual([x[0] for x in results].count("err"), 1, results)
            self.assertEqual([x[1] for x in results if x[0] == "err"], [413], results)
            with service.open_store() as (st, _):
                self.assertEqual(len(st.attachments("sample", sid)), 1)

    def test_base64_upload_rechecks_quota_inside_write_lock(self):
        with isolated_env(auth_enabled=True) as env:
            admin, sid = self._admin_and_sample(env)
            auth.set_quota(admin["id"], int(auth.usage_mb(admin["id"])) + 1)
            public = auth.get_user(admin["id"])
            blob = base64.b64encode(b"x" * (3 * 1024 * 1024)).decode("ascii")
            calls = []
            orig_blocker = auth.quota_blocker

            def flaky(uid, extra=0.0):
                calls.append(bool(service._WRITE_LOCK.locked()))
                if len(calls) == 1:
                    return None          # 模拟早先预检通过（并发尚未落库）
                return orig_blocker(uid, extra)

            token = auth.set_current(public)
            try:
                with mock.patch.object(auth, "quota_blocker", side_effect=flaky):
                    with self.assertRaises(HTTPException) as cm:
                        write_attachments.upload_attachment(
                            write_attachments.AttachIn(
                                owner_type="sample", owner_id=sid,
                                name="big.bin", b64=blob))
            finally:
                auth.reset_current(token)
            self.assertEqual(cm.exception.status_code, 413)
            self.assertEqual(calls, [False, True])
            with service.open_store() as (st, _):
                self.assertEqual(len(st.attachments("sample", sid)), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
