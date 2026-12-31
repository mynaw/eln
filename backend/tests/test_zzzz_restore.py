# -*- coding: utf-8 -*-
"""回归：备份恢复（隔离 DB/DATA/BACKUP_ROOT）——数据回滚、自动预备份、附件/config 同步、
老备份缺表补建、带空格/# 的备份路径（URI 转义）、路径穿越与权限校验。

放在最后运行（test_zzzz_），所有请求在临时目录里完成，不碰正式数据。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from _eln_tmp import track_temp

from app import backup_api
from app.main import app


class RestoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="eln2-restore-"))
        track_temp(self.tmp)          # 即使 tearDown 时 worker 线程还占着库，退出时兜底清理
        self.old_db = os.environ.get("ELN_DB")
        self.old_data = os.environ.get("ELN_DATA")
        os.environ["ELN_DB"] = str(self.tmp / "eln.db")
        os.environ["ELN_DATA"] = str(self.tmp / "data")
        self.data_dir = self.tmp / "data"
        self.data_dir.mkdir()
        # 故意带空格和 #：SQLite URI 必须转义
        self.backup_root = self.tmp / "user backups #1"
        self.backup_root.mkdir()
        self.patches = [
            mock.patch.object(backup_api, "BACKUP_ROOT", self.backup_root),
            mock.patch.object(backup_api, "DATA_DIR", self.data_dir),
        ]
        for p in self.patches:
            p.start()
        self.client = TestClient(app)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        if self.old_db is None:
            os.environ.pop("ELN_DB", None)
        else:
            os.environ["ELN_DB"] = self.old_db
        if self.old_data is None:
            os.environ.pop("ELN_DATA", None)
        else:
            os.environ["ELN_DATA"] = self.old_data
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _backup(self) -> dict:
        r = self.client.post("/api/backup/user-data")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _add(self, name: str) -> int:
        r = self.client.post("/api/samples", json={"name": name, "smiles": "CCO"})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def test_roundtrip_auto_backup_attachments_config(self):
        (self.data_dir / "settings.json").write_text('{"a": 1}', "utf-8")
        sid_a = self._add("RESTORE-A")
        b0 = self._backup()

        # 备份之后：新增样品 B、给 A 传附件、改 settings、多出 accounts.json
        sid_b = self._add("RESTORE-B")
        up = self.client.post("/api/attachments", json={
            "owner_type": "sample", "owner_id": sid_a, "name": "after.txt",
            "b64": base64.b64encode(b"after backup").decode()})
        self.assertEqual(up.status_code, 200, up.text)
        (self.data_dir / "settings.json").write_text('{"a": 2}', "utf-8")
        (self.data_dir / "accounts.json").write_text('{"users": []}', "utf-8")

        r = self.client.post("/api/backup/user-data/restore", json={"name": b0["name"]})
        self.assertEqual(r.status_code, 200, r.text)
        res = r.json()
        self.assertEqual(res["name"], b0["name"])
        self.assertNotEqual(res["auto_backup"], b0["name"])

        # 数据回到 b0：A 在，B 不在
        names = {x["name"] for x in self.client.get("/api/samples").json()}
        self.assertIn("RESTORE-A", names)
        self.assertNotIn("RESTORE-B", names)
        # 恢复后的 A 没有附件登记；磁盘附件也清空（b0 里没有附件）
        detail = self.client.get(f"/api/samples/{sid_a}").json()
        self.assertEqual(detail["attachments"], [])
        att_dir = self.tmp / "attachments"
        left = [p for p in att_dir.rglob("*") if p.is_file()] if att_dir.is_dir() else []
        self.assertEqual(left, [], f"附件目录未清空：{left}")

        # 配置镜像：settings 回到 1，备份没有的 accounts.json 被清掉
        self.assertEqual(json.loads((self.data_dir / "settings.json").read_text("utf-8")),
                         {"a": 1})
        self.assertFalse((self.data_dir / "accounts.json").exists())

        # 自动预备份带 _prerestore 后缀 + manifest 标注，和手动备份区分
        self.assertTrue(res["auto_backup"].endswith("_prerestore"), res["auto_backup"])
        auto = self.backup_root / res["auto_backup"]
        mf = json.loads((auto / "manifest.json").read_text("utf-8"))
        self.assertEqual(mf["kind"], "pre_restore")
        self.assertEqual(mf["restored_from"], b0["name"])
        self.assertIn("恢复前自动备份", mf["note"])
        manual_mf = json.loads(
            (self.backup_root / b0["name"] / "manifest.json").read_text("utf-8"))
        self.assertEqual(manual_mf["kind"], "manual")
        self.assertFalse(b0["name"].endswith("_prerestore"))
        # 自动预备份确实保存了恢复前的状态（含 B 与附件）
        self.assertTrue((auto / "manifest.json").is_file())
        con = sqlite3.connect(auto / "eln.db")
        try:
            names = {r[0] for r in con.execute("SELECT name FROM samples")}
            n_att = con.execute("SELECT COUNT(*) FROM attachments").fetchone()[0]
        finally:
            con.close()
        self.assertIn("RESTORE-B", names)
        self.assertGreaterEqual(n_att, 1)
        # 备份列表能看到两份 + 自动备份，且 kind 标注正确
        items = {x["name"]: x for x in self.client.get("/api/backup/user-data/list").json()["items"]}
        self.assertTrue({b0["name"], res["auto_backup"]} <= set(items))
        self.assertEqual(items[b0["name"]].get("kind"), "manual")
        self.assertEqual(items[res["auto_backup"]].get("kind"), "pre_restore")
        self.assertEqual(items[res["auto_backup"]].get("restored_from"), b0["name"])

    def test_prerestore_backup_can_be_restored_again(self):
        """恢复前自动备份本身也是合法备份名，可再次被恢复（后缀正则放行）。"""
        self._add("BEFORE")
        b0 = self._backup()
        self._add("AFTER")
        r = self.client.post("/api/backup/user-data/restore", json={"name": b0["name"]})
        self.assertEqual(r.status_code, 200, r.text)
        auto = r.json()["auto_backup"]
        self.assertTrue(auto.endswith("_prerestore"))
        r2 = self.client.post("/api/backup/user-data/restore", json={"name": auto})
        self.assertEqual(r2.status_code, 200, r2.text)
        names = {x["name"] for x in self.client.get("/api/samples").json()}
        # 自动预备份是恢复开始前的快照：BEFORE 仍在，且把 AFTER 找回来了
        self.assertEqual(names, {"BEFORE", "AFTER"})
        # 再次恢复前的自动备份同样带后缀
        self.assertTrue(r2.json()["auto_backup"].endswith("_prerestore"))

    def test_restore_old_backup_creates_missing_tables_and_columns(self):
        sid = self._add("OLD-DB")
        b0 = self._backup()
        # 伪造「旧版本备份」：目录名合规，库删掉 23 自有表 + anomer 列
        old_name = "backup_20250101_000000_deadbeef"
        dst = self.backup_root / old_name
        shutil.copytree(self.backup_root / b0["name"], dst)
        con = sqlite3.connect(dst / "eln.db")
        try:
            con.execute("DROP TABLE IF EXISTS record_signatures")
            con.execute("DROP TABLE IF EXISTS reaction_templates")
            con.execute("DROP TABLE IF EXISTS record_versions")
            con.execute("ALTER TABLE samples DROP COLUMN anomer")
            con.commit()
        finally:
            con.close()

        r = self.client.post("/api/backup/user-data/restore", json={"name": old_name})
        self.assertEqual(r.status_code, 200, r.text)
        con = sqlite3.connect(self.tmp / "eln.db")
        try:
            tables = {x[0] for x in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            cols = {x[1] for x in con.execute("PRAGMA table_info(samples)")}
        finally:
            con.close()
        self.assertTrue({"record_signatures", "reaction_templates", "record_versions"} <= tables)
        self.assertIn("anomer", cols)
        # 依赖这些表的接口应正常，不再 "no such table"
        self.assertEqual(self.client.get(f"/api/sign/status/sample/{sid}").status_code, 200)
        self.assertEqual(self.client.get("/api/rtemplates").status_code, 200)

    def test_restore_validation_and_admin(self):
        self.assertEqual(self.client.post(
            "/api/backup/user-data/restore", json={"name": "../evil"}).status_code, 400)
        self.assertEqual(self.client.post("/api/backup/user-data/restore",
                                          json={"name": "backup_20990101_000000_aaaaaaaa"}).status_code, 404)
        # 非对象 JSON 现在是 422，不是 500
        bad = self.client.post("/api/backup/user-data/restore", json=["x"])
        self.assertIn(bad.status_code, (400, 422))

        user = {"id": "u_x", "name": "normal", "role": "user"}
        with mock.patch.object(backup_api, "auth_on", return_value=True), \
                mock.patch.object(backup_api.auth, "session_user", return_value=user):
            r = self.client.post("/api/backup/user-data/restore",
                                 json={"name": "backup_20250101_000000_deadbeef"})
            self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
