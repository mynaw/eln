# -*- coding: utf-8 -*-
"""侧栏整库备份落盘回归：POST /api/export/backup-to-disk。

修复背景：pywebview 6.2.1 的 ALLOW_DOWNLOADS 默认为 False，桌面端 <a href>
下载会被静默取消（后端打包成功但无文件、无提示）。侧栏备份改为后端直接落盘。

注意：环境变量与 DB 覆盖都在 setUpClass 内完成，不在模块导入阶段改全局，
以免 discover 导入顺序影响其它测试模块的 config 初始化。
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from _eln_tmp import track_temp

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="eln2-bakdisk-"))
track_temp(TMP)

if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from app import config  # noqa: E402
from app.main import app  # noqa: E402


class BackupToDiskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dl = TMP / "Downloads"
        dl.mkdir(parents=True, exist_ok=True)
        cls._env = mock.patch.dict(os.environ, {
            "ELN_AUTH": "0",
            "ELN_BACKUP_DOWNLOAD_DIR": str(dl),
        })
        cls._env.start()
        cls._token = config.set_db_override(str(TMP / "data" / "eln.db"))
        config.ensure_db()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        config.reset_db_override(cls._token)
        cls._env.stop()

    def test_backup_to_disk_writes_verified_zip(self):
        r = self.client.post("/api/export/backup-to-disk", json={})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertTrue(d["name"].startswith("ELN2-backup-"))
        p = Path(d["path"])
        self.assertTrue(p.is_file(), f"备份文件不存在：{p}")
        self.assertEqual(p.parent, TMP / "Downloads")
        self.assertEqual(d["size"], p.stat().st_size)
        self.assertGreater(d["size"], 0)
        self.assertGreaterEqual(d["files"], 1)
        with zipfile.ZipFile(p) as zf:
            names = zf.namelist()
            self.assertIn("eln.db", names)
            check_db = TMP / "check.db"
            check_db.write_bytes(zf.read("eln.db"))
            self.assertEqual(
                sqlite3.connect(check_db).execute("PRAGMA integrity_check").fetchone()[0],
                "ok",
            )

    def test_backup_to_disk_creates_distinct_files(self):
        a = self.client.post("/api/export/backup-to-disk", json={}).json()
        b = self.client.post("/api/export/backup-to-disk", json={}).json()
        self.assertNotEqual(a["name"], b["name"])
        self.assertTrue(Path(a["path"]).is_file())
        self.assertTrue(Path(b["path"]).is_file())


if __name__ == "__main__":
    unittest.main()
