# -*- coding: utf-8 -*-
"""2026-12-30 复审修复回归：库锁绕过、存量父子库删除、ref_code 复制、按序匹配、票据限额。"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import app  # noqa: E402
from app.service import src_import  # noqa: E402


class RereviewFixesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH")}
        cls._tmp = tempfile.mkdtemp(prefix="eln2-rereview-")
        os.environ["ELN_DATA"] = str(Path(cls._tmp) / "data")
        os.environ["ELN_DB"] = str(Path(cls._tmp) / "data" / "eln.db")
        os.environ["ELN_AUTH"] = "0"
        cls._token = config.set_db_override(os.environ["ELN_DB"])
        config.ensure_db()
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        config.reset_db_override(cls._token)
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _lib(self, name: str, kind: str) -> int:
        r = self.client.post("/api/collections", json={"name": name, "kind": kind})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _reaction(self, title: str, cid: int) -> int:
        r = self.client.post("/api/reactions", json={"title": title, "collection_id": cid})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _raw_db(self) -> sqlite3.Connection:
        con = sqlite3.connect(os.environ["ELN_DB"])
        con.row_factory = sqlite3.Row
        return con

    # ---------------------------------------------------------------- 库锁绕过
    def test_locked_library_blocks_single_unlock_branch_and_all_record_writes(self):
        lib = self._lib("__复审库锁__", "reaction")
        rid = self._reaction("__复审锁反应__", lib)
        try:
            r = self.client.post(f"/api/collections/{lib}/lock", json={"locked": True})
            self.assertEqual(r.status_code, 200, r.text)
            # 分支、单条解锁都必须被库锁拒绝
            self.assertEqual(self.client.post(f"/api/reactions/{rid}/branch").status_code, 423)
            self.assertEqual(self.client.post("/api/lock", json={
                "kind": "reaction", "id": rid, "locked": False}).status_code, 423)
            # 即使记录被外部改成 locked=0，只要库仍锁定，记录写入口也不得放行
            con = self._raw_db()
            con.execute("UPDATE reactions SET locked=0 WHERE id=?", (rid,))
            con.commit()
            con.close()
            self.assertEqual(self.client.patch(f"/api/reactions/{rid}", json={
                "title": "不应写入"}).status_code, 423)
            self.assertEqual(self.client.delete(f"/api/reactions/{rid}").status_code, 423)
            # 先解锁库，恢复正常
            self.assertEqual(self.client.post(f"/api/collections/{lib}/lock", json={
                "locked": False}).status_code, 200)
            self.assertEqual(self.client.delete(f"/api/reactions/{rid}").status_code, 200)
        finally:
            self.client.post(f"/api/collections/{lib}/lock", json={"locked": False})
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/collections/{lib}")

    def test_locked_library_blocks_signature_unlock_until_library_unlocked(self):
        lib = self._lib("__复审签名锁__", "reaction")
        rid = self._reaction("__复审签名锁反应__", lib)
        try:
            with mock.patch.dict(os.environ, {"ELN_SIGN_PW": "rereview-archive-pass"}):
                sg = self.client.post("/api/sign", json={
                    "kind": "reaction", "id": rid, "meaning": "作者"})
                self.assertEqual(sg.status_code, 200, sg.text)
                self.assertEqual(self.client.post(f"/api/collections/{lib}/lock", json={
                    "locked": True}).status_code, 200)
                blocked = self.client.post("/api/sign/unlock", json={
                    "kind": "reaction", "id": rid, "password": "rereview-archive-pass"})
                self.assertEqual(blocked.status_code, 423, blocked.text)
                self.assertEqual(self.client.post(f"/api/collections/{lib}/lock", json={
                    "locked": False}).status_code, 200)
                ok = self.client.post("/api/sign/unlock", json={
                    "kind": "reaction", "id": rid, "password": "rereview-archive-pass"})
                self.assertEqual(ok.status_code, 200, ok.text)
            self.assertEqual(self.client.delete(f"/api/reactions/{rid}").status_code, 200)
        finally:
            self.client.post(f"/api/collections/{lib}/lock", json={"locked": False})
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/collections/{lib}")

    # ---------------------------------------------------------------- 存量子库
    def test_deleting_legacy_parent_promotes_children_without_orphans(self):
        s_parent = self._lib("__复审父药剂库__", "sample")
        r_parent = self._lib("__复审父反应库__", "reaction")
        con = self._raw_db()
        s_child = con.execute(
            "INSERT INTO collections(name,parent_id,kind,is_default,locked) VALUES(?,?,?,0,0)",
            ("__复审子药剂库__", s_parent, "sample")).lastrowid
        r_child = con.execute(
            "INSERT INTO collections(name,parent_id,kind,is_default,locked) VALUES(?,?,?,0,0)",
            ("__复审子反应库__", r_parent, "reaction")).lastrowid
        con.commit()
        con.close()
        sid = rid = None
        try:
            sid = self.client.post("/api/samples", json={
                "name": "__复审子库药剂__", "collection_id": s_child}).json()["id"]
            rid = self._reaction("__复审子库反应__", r_child)
            def_s = next(c["id"] for c in self.client.get("/api/collections?kind=sample").json()["items"]
                         if c["is_default"])
            def_r = next(c["id"] for c in self.client.get("/api/collections?kind=reaction").json()["items"]
                         if c["is_default"])
            self.assertEqual(self.client.delete(f"/api/collections/{s_parent}").status_code, 200)
            self.assertEqual(self.client.delete(f"/api/collections/{r_parent}").status_code, 200)
            cols = {c["id"]: c for c in self.client.get("/api/collections").json()["items"]}
            self.assertNotIn(s_parent, cols)
            self.assertNotIn(r_parent, cols)
            self.assertEqual(cols[s_child]["parent_id"], def_s)
            self.assertEqual(cols[r_child]["parent_id"], def_r)
            self.assertEqual(self.client.get(f"/api/samples/{sid}").json()["record"]["collection_id"], s_child)
            self.assertEqual(self.client.get(f"/api/reactions/{rid}").json()["record"]["collection_id"], r_child)
            orph = self.client.get("/api/collections").json()["orphan"]
            self.assertEqual(orph, {"samples": 0, "reactions": 0})
        finally:
            if sid:
                self.client.delete(f"/api/samples/{sid}")
            if rid:
                self.client.delete(f"/api/reactions/{rid}")
            for x in (s_parent, r_parent, s_child, r_child):
                if x:
                    self.client.delete(f"/api/collections/{x}")

    def test_legacy_locked_default_library_is_unlocked_on_store_open(self):
        with tempfile.TemporaryDirectory(dir=self._tmp) as d:
            db, att = Path(d) / "eln.db", Path(d) / "attachments"
            store_mod = src_import("store")
            st = store_mod.Store(str(db), attach_dir=str(att))
            def_r = st.default_collection_id("reaction")
            rid = st.add_reaction(title="默认库遗留反应", collection_id=def_r)
            st.conn.execute("UPDATE collections SET locked=1 WHERE id=?", (def_r,))
            st.conn.execute("UPDATE reactions SET locked=1, locked_at='2026-12-30T20:00+08:00' WHERE id=?",
                            (rid,))
            st.conn.commit()
            st.conn.close()
            st2 = store_mod.Store(str(db), attach_dir=str(att))
            self.assertEqual(dict(st2.one("SELECT locked FROM collections WHERE id=?", (def_r,)))["locked"], 0)
            self.assertEqual(dict(st2.one("SELECT locked FROM reactions WHERE id=?", (rid,)))["locked"], 0)
            st2.conn.close()

    # ---------------------------------------------------------------- 组分复制/匹配
    def test_ref_code_survives_branch_and_version_restore(self):
        lib = self._lib("__复审批量库__", "reaction")
        rid = self._reaction("__复审手填编号反应__", lib)
        branch_id = None
        try:
            for label in ("7-48", "7-49"):
                r = self.client.post(f"/api/reactions/{rid}/components",
                                     json={"role": "反应物", "label": label})
                self.assertEqual(r.status_code, 200, r.text)
            sync = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                    json={"smiles": "CCO.CCN>>CC=O"})
            self.assertEqual(sync.status_code, 200, sync.text)
            self.assertEqual(len(sync.json()["matched_by_order"]), 2, sync.text)
            br = self.client.post(f"/api/reactions/{rid}/branch")
            self.assertEqual(br.status_code, 200, br.text)
            branch_id = br.json()["id"]
            bcomps = self.client.get(f"/api/reactions/{branch_id}").json()["comps"]
            self.assertEqual({c["ref_code"] for c in bcomps if c["ref_code"]},
                             {"7-48", "7-49"}, bcomps)
            # 保存改动前后的 save 快照再恢复，ref_code 不能丢
            self.assertEqual(self.client.patch(f"/api/reactions/{rid}", json={
                "title": "__复审手填编号反应_改__"}).status_code, 200)
            rst = self.client.post(f"/api/versions/reaction/{rid}/restore", json={"which": "save"})
            self.assertEqual(rst.status_code, 200, rst.text)
            comps = self.client.get(f"/api/reactions/{rid}").json()["comps"]
            self.assertEqual({c["ref_code"] for c in comps if c["ref_code"]},
                             {"7-48", "7-49"}, comps)
        finally:
            if branch_id:
                self.client.delete(f"/api/reactions/{branch_id}")
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/collections/{lib}")

    def test_scheme_sync_with_existing_scheme_rows_binds_plain_row(self):
        lib = self._lib("__复审匹配库__", "reaction")
        rid = self._reaction("__复审匹配反应__", lib)
        try:
            s1 = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                  json={"smiles": "CCO>>CC=O"})
            self.assertEqual(s1.status_code, 200, s1.text)
            r = self.client.post(f"/api/reactions/{rid}/components",
                                 json={"role": "反应物", "label": "7-48"})
            self.assertEqual(r.status_code, 200, r.text)
            s2 = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                  json={"smiles": "CCO.CCN>>CC=O"})
            self.assertEqual(s2.status_code, 200, s2.text)
            body = s2.json()
            self.assertEqual(len(body.get("matched_by_order", [])), 1, body)
            self.assertEqual(body["matched_by_order"][0]["ref_code"], "7-48", body)
            self.assertEqual(body["matched_by_order"][0]["label"], "CCN", body)
            comps = self.client.get(f"/api/reactions/{rid}").json()["comps"]
            self.assertEqual(len(comps), 3, [(c["role"], c["label"], c["ref_code"]) for c in comps])
            self.assertEqual({c["label"] for c in comps}, {"CCO", "CCN", "CC=O"})
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/collections/{lib}")

    # ---------------------------------------------------------------- 票据限额
    def test_view_ticket_paths_are_bounded(self):
        r = self.client.post("/api/view-tickets", json={
            "paths": [f"/api/attachment/{i}" for i in range(51)]})
        self.assertEqual(r.status_code, 422, r.text[:200])
        r = self.client.post("/api/view-tickets", json={
            "paths": ["/api/attachment/" + "x" * 3000]})
        self.assertEqual(r.status_code, 400, r.text[:200])


if __name__ == "__main__":
    unittest.main()
