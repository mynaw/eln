# -*- coding: utf-8 -*-
"""回归：用户数据备份（独立目录、清单文件数一致、库完整性、非管理员拒绝）。"""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import backup_api
from app.main import app


class UserBackupTest(unittest.TestCase):
    def test_two_backups_isolated_and_complete(self):
        tmp = Path(tempfile.mkdtemp(prefix="eln2-bk-"))
        try:
            with mock.patch.object(backup_api, "BACKUP_ROOT", tmp):
                client = TestClient(app)
                r1 = client.post("/api/backup/user-data")
                r2 = client.post("/api/backup/user-data")
                self.assertEqual(r1.status_code, 200, r1.text)
                self.assertEqual(r2.status_code, 200, r2.text)
                d1, d2 = Path(r1.json()["dir"]), Path(r2.json()["dir"])
                self.assertNotEqual(d1, d2)
                self.assertTrue(d1.name.startswith("backup_") and d1.is_dir())
                for resp, d in ((r1.json(), d1), (r2.json(), d2)):
                    mf = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
                    actual = [p for p in d.rglob("*") if p.is_file()]
                    self.assertEqual(mf["files"], len(actual))
                    self.assertEqual(resp["files"], len(actual))
                    self.assertTrue((d / "eln.db").is_file())
                    con = sqlite3.connect(d / "eln.db")
                    try:
                        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    finally:
                        con.close()
                lst = client.get("/api/backup/user-data/list")
                self.assertEqual(lst.status_code, 200, lst.text)
                self.assertEqual({x["name"] for x in lst.json()["items"]},
                                 {d1.name, d2.name})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_non_admin_denied_in_account_mode(self):
        user = {"id": "u_x", "name": "normal", "role": "user"}
        with mock.patch.object(backup_api, "auth_on", return_value=True), \
                mock.patch.object(backup_api.auth, "session_user", return_value=user):
            client = TestClient(app)
            self.assertEqual(client.post("/api/backup/user-data").status_code, 403)
            self.assertEqual(client.get("/api/backup/user-data/list").status_code, 403)
            self.assertEqual(client.post("/api/backup/user-data/open-folder").status_code, 403)


if __name__ == "__main__":
    unittest.main()
