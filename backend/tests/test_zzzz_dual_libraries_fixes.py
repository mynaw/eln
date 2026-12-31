# -*- coding: utf-8 -*-
"""2026-12-30 双库审查修复回归：迁移幂等/旧库归一/签名兼容/导出范围/发送副本/标签/集合原子性/仅英文名导入。"""
from __future__ import annotations

import base64
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import config, sign_api  # noqa: E402
from app.main import app  # noqa: E402


class DualLibraryFixesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH")}
        cls._tmp = tempfile.mkdtemp(prefix="eln2-dual-fixes-")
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

    # ---------------------------------------------------------------- helpers
    def _lib(self, name: str, kind: str, parent_id: int | None = None) -> int:
        r = self.client.post("/api/collections",
                             json={"name": name, "kind": kind, "parent_id": parent_id})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _sample(self, name: str, collection_id: int, **kw) -> int:
        r = self.client.post("/api/samples",
                             json={"name": name, "collection_id": collection_id, **kw})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _reaction(self, title: str, collection_id: int, **kw) -> int:
        r = self.client.post("/api/reactions",
                             json={"title": title, "collection_id": collection_id, **kw})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _store(self, path: Path, attach: Path):
        from app.service import src_import
        return src_import("store").Store(str(path), attach_dir=str(attach))

    def _cleanup_collection(self, coll_id: int) -> None:
        self.client.delete(f"/api/collections/{coll_id}")

    # ---------------------------------------------------------------- migration
    def test_fresh_db_has_only_two_defaults_and_no_ghost_library(self):
        with tempfile.TemporaryDirectory(dir=self._tmp) as d:
            db, att = Path(d) / "eln.db", Path(d) / "attachments"
            st = self._store(db, att)
            cols = [dict(r) for r in st.collections()]
            self.assertEqual(
                {(c["kind"], c["is_default"]) for c in cols},
                {("sample", 1), ("reaction", 1)},
                cols,
            )
            self.assertEqual(len(cols), 2)
            self.assertFalse(any(c["name"] == "尿嘧啶核苷库" for c in cols))
            self.assertFalse(any(c["name"] == "我的实验" for c in cols))
            st.add_sample(name="首条药剂")
            st.conn.close()

            st2 = self._store(db, att)
            cols2 = [dict(r) for r in st2.collections()]
            self.assertEqual(len(cols2), 2, cols2)
            self.assertFalse(any(c["name"] == "尿嘧啶核苷库" for c in cols2))
            st2.conn.close()

    def test_renamed_or_deleted_uracil_library_is_not_recreated(self):
        with tempfile.TemporaryDirectory(dir=self._tmp) as d:
            db, att = Path(d) / "eln.db", Path(d) / "attachments"
            st = self._store(db, att)
            uid = st.add_collection("尿嘧啶核苷库", None, "sample")
            st.add_sample(name="老药剂", collection_id=uid)
            st.conn.close()

            # 模拟修复前的双库库：没有迁移标记（旧逻辑每次打开都按库名重建）。
            con = sqlite3.connect(str(db))
            con.execute("DELETE FROM meta WHERE key='dual_libraries_migrated'")
            con.commit()
            con.close()

            st2 = self._store(db, att)
            st2.rename_collection(uid, "我的药剂库")
            st2.conn.close()
            con = sqlite3.connect(str(db))
            con.execute("DELETE FROM meta WHERE key='dual_libraries_migrated'")
            con.commit()
            con.close()

            st3 = self._store(db, att)
            cols = [dict(r) for r in st3.collections()]
            self.assertFalse(any(c["name"] == "尿嘧啶核苷库" for c in cols), cols)
            self.assertTrue(any(c["name"] == "我的药剂库" and c["kind"] == "sample" for c in cols), cols)
            st3.conn.close()

    def test_legacy_samples_on_reaction_or_null_are_normalized_once(self):
        with tempfile.TemporaryDirectory(dir=self._tmp) as d:
            db, att = Path(d) / "eln.db", Path(d) / "attachments"
            st = self._store(db, att)
            u = st.add_collection("尿嘧啶核苷库", None, "sample")
            rl = st.add_collection("旧反应库", None, "reaction")
            sid = st.add_sample(name="旧归属药剂", collection_id=u)
            col_id = st.add_sample(name="无归属药剂")
            st.conn.close()

            # 模拟旧库：一条挂在反应集合下，一条 collection_id 为 NULL。
            con = sqlite3.connect(str(db))
            con.execute("UPDATE samples SET collection_id=? WHERE id=?", (rl, sid))
            con.execute("UPDATE samples SET collection_id=NULL WHERE id=?", (col_id,))
            con.execute("DELETE FROM meta WHERE key='dual_libraries_migrated'")
            con.commit()
            con.close()

            st2 = self._store(db, att)
            a = dict(st2.sample(sid))
            b = dict(st2.sample(col_id))
            self.assertEqual(a["collection_id"], u, a)
            self.assertEqual(b["collection_id"], u, b)
            cols = [dict(r) for r in st2.collections()]
            self.assertEqual(sum(1 for c in cols if c["kind"] == "sample" and c["name"] == "尿嘧啶核苷库"), 1)
            st2.conn.close()

    # ---------------------------------------------------------------- exports
    def test_export_collection_respects_library_kind_and_relations(self):
        lib_a = self._lib("__导出限制库A__", "sample")
        lib_b = self._lib("__导出限制库B__", "sample")
        lib_r = self._lib("__导出限制反应库__", "reaction")
        s_a = s_b = rid = None
        try:
            s_a = self._sample("__EXPORT_A_UNIQUE__", lib_a, smiles="CCO")
            s_b = self._sample("__EXPORT_B_UNIQUE__", lib_b, smiles="CCN")
            rid = self._reaction("__EXPORT_RX_UNIQUE__", lib_r)
            rc = self.client.post(f"/api/reactions/{rid}/components",
                                  json={"role": "反应物", "sample_id": s_a})
            self.assertEqual(rc.status_code, 200, rc.text)

            # 1) 药剂库 .eln 只含本库药剂
            r = self.client.get("/api/export/eln", params={"collection": lib_a})
            self.assertEqual(r.status_code, 200, r.text[:200])
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                blob = "\n".join(
                    z.read(n).decode("utf-8", "ignore") for n in z.namelist()
                    if not n.endswith((".png", ".jpg", ".jpeg", ".pdf", ".docx", ".zip"))
                )
                self.assertIn("__EXPORT_A_UNIQUE__", blob + "\n".join(z.namelist()))
                self.assertNotIn("__EXPORT_B_UNIQUE__", blob + "\n".join(z.namelist()))

            # 2) 集合 Markdown zip 同样只含本库药剂
            r = self.client.get(f"/api/export/collection/{lib_a}?fmt=zip")
            self.assertEqual(r.status_code, 200, r.text[:200])
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                names = z.namelist()
                self.assertTrue(any("__EXPORT_A_UNIQUE__" in n for n in names), names)
                self.assertFalse(any("__EXPORT_B_UNIQUE__" in n for n in names), names)

            # 3) 反应库导出只带该库反应 + 真正被组分关联的药剂，不带无关药剂 B
            r = self.client.get("/api/export/eln", params={"collection": lib_r})
            self.assertEqual(r.status_code, 200, r.text[:200])
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                blob = "\n".join(
                    z.read(n).decode("utf-8", "ignore") for n in z.namelist()
                    if not n.endswith((".png", ".jpg", ".jpeg", ".pdf", ".docx", ".zip"))
                ) + "\n" + "\n".join(z.namelist())
                self.assertIn("__EXPORT_RX_UNIQUE__", blob)
                self.assertIn("__EXPORT_A_UNIQUE__", blob)
                self.assertNotIn("__EXPORT_B_UNIQUE__", blob)
        finally:
            if rid:
                self.client.delete(f"/api/reactions/{rid}")
            for sid in (s_a, s_b):
                if sid:
                    self.client.delete(f"/api/samples/{sid}")
            for lib in (lib_a, lib_b, lib_r):
                self._cleanup_collection(lib)

    # ---------------------------------------------------------------- send copy
    def test_send_sample_copy_gets_new_timestamps(self):
        lib_a = self._lib("__发送副本源库__", "sample")
        lib_b = self._lib("__发送副本目标库__", "sample")
        sid = sid2 = None
        try:
            sid = self._sample("__发送副本药剂__", lib_a, smiles="CCO")
            blk = self.client.post("/api/blocks", json={
                "owner_type": "sample", "owner_id": sid, "kind": "text",
                "content": {"md": "副本时间戳测试"}})
            self.assertEqual(blk.status_code, 200, blk.text)
            sent = self.client.post(f"/api/samples/{sid}/send",
                                    json={"target_collection_id": lib_b})
            self.assertEqual(sent.status_code, 200, sent.text)
            sid2 = sent.json()["id"]
            d = self.client.get(f"/api/samples/{sid2}").json()
            self.assertTrue(d["record"]["created"], d["record"])
            self.assertTrue(d["record"]["updated"], d["record"])
            self.assertIsNone(d["record"]["locked_at"])
            self.assertEqual(len(d["blocks"]), 1)
            self.assertTrue(d["blocks"][0]["created"], d["blocks"][0])
            self.assertTrue(d["blocks"][0]["updated"], d["blocks"][0])
        finally:
            for x in (sid, sid2):
                if x:
                    self.client.delete(f"/api/samples/{x}")
            self._cleanup_collection(lib_a)
            self._cleanup_collection(lib_b)

    # ---------------------------------------------------------------- labels
    def test_batch_labels_for_sample_library_use_sample_kind(self):
        lib = self._lib("__标签药剂库__", "sample")
        sid = None
        try:
            sid = self._sample("__标签药剂__", lib, smiles="CCO")
            r = self.client.get("/api/print/labels.pdf", params={
                "collection": str(lib), "tab": "samples",
                "copies": 1, "structure": 0, "preset": "brady-38x19"})
            self.assertEqual(r.status_code, 200, r.text[:300])
            self.assertIn("pdf", r.headers.get("content-type", ""))
            self.assertEqual(r.headers.get("x-label-count"), "1")
        finally:
            if sid:
                self.client.delete(f"/api/samples/{sid}")
            self._cleanup_collection(lib)

    # ---------------------------------------------------------------- collections
    def test_patch_collection_is_atomic_and_default_cannot_be_nested(self):
        lib = self._lib("__集合原子性__", "sample")
        root = None
        chain: list[int] = []
        try:
            # 名称 + 非法父库：400 且名称保持不变
            r = self.client.patch(f"/api/collections/{lib}",
                                  json={"name": "__不应落库的新名__", "parent_id": lib})
            self.assertEqual(r.status_code, 400, r.text)
            cols = self.client.get("/api/collections?kind=sample").json()["items"]
            me = next(c for c in cols if c["id"] == lib)
            self.assertEqual(me["name"], "__集合原子性__", me)

            # 默认库禁止挂到普通库下面
            default_s = next(c["id"] for c in cols if c["is_default"])
            r = self.client.patch(f"/api/collections/{default_s}", json={"parent_id": lib})
            self.assertEqual(r.status_code, 400, r.text)

            # [子库功能已注释 2026-12-30，代码保留待恢复]
            # # 21 层深链也不能成环
            # root = self._lib("__深链root__", "sample")
            # chain = [root]
            # parent = root
            # for i in range(20):
            #     parent = self._lib(f"__深链{i}__", "sample", parent_id=parent)
            #     chain.append(parent)
            # r = self.client.patch(f"/api/collections/{root}", json={"parent_id": parent})
            # self.assertEqual(r.status_code, 400, r.text)
            # 子库功能已关闭：不能新建子库，也不能设置上级库
            r = self.client.post("/api/collections", json={"name": "__子库__", "kind": "sample",
                                                          "parent_id": lib})
            self.assertEqual(r.status_code, 400, r.text)
            r = self.client.patch(f"/api/collections/{lib}", json={"parent_id": default_s})
            self.assertEqual(r.status_code, 400, r.text)
        finally:
            for cid in reversed(chain):
                self.client.delete(f"/api/collections/{cid}")
            if lib:
                self._cleanup_collection(lib)

    # ---------------------------------------------------------------- import
    def test_import_english_name_only_is_not_skipped(self):
        lib = self._lib("__英文名导入库__", "sample")
        ids: list[int] = []
        try:
            for fn, csv_text, expect_name in (
                ("english_only.csv", "英文名,存量\nEthanolSkip,5\n", "EthanolSkip"),
                ("english_smiles.csv", "英文名,SMILES\nEthanolImport,CCO\n", "EthanolImport"),
            ):
                b64 = "data:text/csv;base64," + base64.b64encode(csv_text.encode("utf-8")).decode("ascii")
                r = self.client.post("/api/import/library", json={
                    "name": fn, "b64": b64, "collection_id": lib})
                self.assertEqual(r.status_code, 200, r.text)
                body = r.json()
                self.assertEqual(body["imported"], 1, body)
                self.assertEqual(body["skipped"], 0, body)
            items = self.client.get(f"/api/samples?collection={lib}").json()
            ids = [x["id"] for x in items]
            names = {x["name"] for x in items}
            self.assertIn("EthanolSkip", names, items)
            self.assertIn("EthanolImport", names, items)
            self.assertNotIn("CCO", names, items)
            skip = next(x for x in items if x["name"] == "EthanolSkip")
            self.assertEqual(skip["name_en"], "EthanolSkip")
            detail = self.client.get(f"/api/samples/{skip['id']}").json()
            self.assertEqual(detail["record"]["amount"], 5.0)
        finally:
            for sid in ids:
                self.client.delete(f"/api/samples/{sid}")
            self._cleanup_collection(lib)

    # ---------------------------------------------------------------- signature compatibility
    def test_legacy_v2_sample_signature_without_name_en_still_verifies(self):
        lib = self._lib("__签名兼容库__", "sample")
        s_old = s_new = None
        conn = sqlite3.connect(os.environ["ELN_DB"])
        conn.row_factory = sqlite3.Row
        try:
            s_old = self._sample("__旧v2签名药剂__", lib)
            # 升级前 v2 哈希里没有 name_en 键：模拟旧签名（当前 name_en 为空）
            h_old = sign_api._content_hash(conn, "sample", s_old, legacy_name_en=True)
            self.assertNotEqual(h_old, sign_api._content_hash(conn, "sample", s_old))
            conn.execute(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status) VALUES(?,?,?,?,?,?)",
                ("sample", s_old, "legacy-v2", "2026-12-29T12:00:00+08:00", h_old, "signed"))
            conn.commit()
            got = self.client.get(f"/api/sign/verify/sample/{s_old}").json()
            self.assertTrue(got["signed"], got)
            self.assertTrue(got["match"], got)
            self.assertEqual(got["hash_scheme"], "legacy-v2", got)

            # 给旧签名补 name_en 属于篡改，不能被兼容分支判成有效
            conn.execute("UPDATE samples SET name_en='Tampered' WHERE id=?", (s_old,))
            conn.commit()
            got = self.client.get(f"/api/sign/verify/sample/{s_old}").json()
            self.assertFalse(got["match"], got)
            conn.execute("UPDATE samples SET name_en=NULL WHERE id=?", (s_old,))
            conn.commit()
            self.assertTrue(self.client.get(f"/api/sign/verify/sample/{s_old}").json()["match"])

            # 新的 v2 签名覆盖 name_en：改了必须验签失败
            s_new = self._sample("__新v2签名药剂__", lib, name_en="OriginalName")
            h_new = sign_api._content_hash(conn, "sample", s_new)
            conn.execute(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status) VALUES(?,?,?,?,?,?)",
                ("sample", s_new, "v2", "2026-12-30T12:00:00+08:00", h_new, "signed"))
            conn.commit()
            self.assertTrue(self.client.get(f"/api/sign/verify/sample/{s_new}").json()["match"])
            conn.execute("UPDATE samples SET name_en='Changed' WHERE id=?", (s_new,))
            conn.commit()
            self.assertFalse(self.client.get(f"/api/sign/verify/sample/{s_new}").json()["match"])
        finally:
            conn.execute("DELETE FROM record_signatures WHERE owner_type='sample' AND owner_id IN (?,?)",
                         (s_old or -1, s_new or -1))
            conn.commit()
            conn.close()
            for sid in (s_old, s_new):
                if sid:
                    self.client.delete(f"/api/samples/{sid}")
            self._cleanup_collection(lib)


if __name__ == "__main__":
    unittest.main()
