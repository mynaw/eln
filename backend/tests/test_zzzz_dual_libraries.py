# -*- coding: utf-8 -*-
"""双库（药剂库 / 反应库同级互不隶属）、中英文名称与发送到库回归。"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = Path(tempfile.mkdtemp(prefix="eln2-duallib-"))
atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import config  # noqa: E402
from app.main import app  # noqa: E402


class DualLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._env = {k: os.environ.get(k) for k in ("ELN_DB", "ELN_DATA", "ELN_AUTH")}
        os.environ["ELN_DATA"] = str(TMP / "data")
        os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
        os.environ["ELN_AUTH"] = "0"
        cls._token = config.set_db_override(os.environ["ELN_DB"])
        config.ensure_db()
        cls.client = TestClient(app)
        assert cls.client.get("/api/collections").status_code == 200

    @classmethod
    def tearDownClass(cls):
        config.reset_db_override(cls._token)
        for k, v in cls._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _lib(self, name: str, kind: str) -> int:
        r = self.client.post("/api/collections", json={"name": name, "kind": kind})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def test_default_libraries_and_kind_isolation(self):
        items = self.client.get("/api/collections").json()["items"]
        defaults = {c["kind"]: c for c in items if c["is_default"]}
        self.assertIn("sample", defaults)
        self.assertIn("reaction", defaults)
        for kind, d in defaults.items():
            r = self.client.delete(f"/api/collections/{d['id']}")
            self.assertEqual(r.status_code, 400)
        # 跨类父子被拒
        rid = self._lib("反应分库", "reaction")
        sid = self._lib("药剂分库", "sample")
        self.assertEqual(self.client.patch(f"/api/collections/{sid}",
                                      json={"parent_id": rid}).status_code, 400)
        self.assertEqual(self.client.patch(f"/api/collections/{rid}",
                                      json={"parent_id": sid}).status_code, 400)

    def test_sample_names_library_filter_and_delete_fallback(self):
        lib = self._lib("核苷对照品", "sample")
        default_s = next(c["id"] for c in self.client.get("/api/collections?kind=sample").json()["items"]
                         if c["is_default"])
        r = self.client.post("/api/samples", json={
            "name": "尿嘧啶", "name_en": "Uracil", "collection_id": lib,
            "smiles": "O=c1cc[nH]c(=O)[nH]1"})
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        d = self.client.get(f"/api/samples/{sid}").json()["record"]
        self.assertEqual(d["name_en"], "Uracil")
        self.assertEqual(d["collection_id"], lib)
        self.assertEqual([x["id"] for x in self.client.get(f"/api/samples?collection={lib}").json()], [sid])
        self.assertEqual(self.client.get(f"/api/samples?collection={default_s}").json(), [])
        self.assertIn("Uracil", self.client.get("/api/samples?q=Uracil").json()[0]["name_en"])
        # 删除库 → 药剂归药剂默认库
        self.assertEqual(self.client.delete(f"/api/collections/{lib}").status_code, 200)
        d2 = self.client.get(f"/api/samples/{sid}").json()["record"]
        self.assertEqual(d2["collection_id"], default_s)

    def test_send_sample_copies_to_another_library(self):
        src_lib = self._lib("源药剂库", "sample")
        dst_lib = self._lib("目标药剂库", "sample")
        r = self.client.post("/api/samples", json={
            "name": "胸腺嘧啶", "name_en": "Thymine", "collection_id": src_lib,
            "smiles": "Cc1c[nH]c(=O)[nH]c1=O"})
        sid = r.json()["id"]
        # 加一条笔记块与绘图，验证复制完整性
        self.assertEqual(self.client.post("/api/blocks", json={
            "owner_type": "sample", "owner_id": sid,
            "kind": "text", "content": {"md": "测试笔记"}}).status_code, 200)
        bad = self.client.post(f"/api/samples/{sid}/send",
                          json={"target_collection_id": src_lib})
        self.assertEqual(bad.status_code, 400)
        sent = self.client.post(f"/api/samples/{sid}/send",
                           json={"target_collection_id": dst_lib})
        self.assertEqual(sent.status_code, 200, sent.text)
        nid = sent.json()["id"]
        self.assertNotEqual(nid, sid)
        orig = self.client.get(f"/api/samples/{sid}").json()
        new = self.client.get(f"/api/samples/{nid}").json()
        self.assertEqual(orig["record"]["collection_id"], src_lib)
        self.assertEqual(new["record"]["collection_id"], dst_lib)
        self.assertEqual(new["record"]["name"], "胸腺嘧啶")
        self.assertEqual(new["record"]["name_en"], "Thymine")
        self.assertEqual(new["record"]["smiles"], orig["record"]["smiles"])
        self.assertEqual(len(new["blocks"]), 1)

    def test_audit_fixes_cross_kind_search_export_and_attachment_send(self):
        """2026-12-30 模拟运行审查发现的回归：跨类归属 / 检索串库 / SDF 500 / 带附件发送 500。"""
        import base64
        s_lib = self._lib("审查药剂库", "sample")
        s_lib2 = self._lib("审查药剂库2", "sample")
        r_lib = self._lib("审查反应库", "reaction")
        a = self.client.post("/api/samples", json={
            "name": "审查苯甲酸", "name_en": "AuditBenzoic", "collection_id": s_lib,
            "smiles": "O=C(O)c1ccccc1"}).json()["id"]
        b = self.client.post("/api/samples", json={
            "name": "审查乙醇", "name_en": "AuditEthanol", "collection_id": s_lib2,
            "smiles": "CCO"}).json()["id"]
        # 1. 跨类库归属一律拒绝（两类库 id 空间重叠）
        self.assertEqual(self.client.patch(f"/api/samples/{a}",
                                      json={"collection_id": r_lib}).status_code, 400)
        self.assertEqual(self.client.post("/api/samples",
                                      json={"name": "错库药剂", "collection_id": r_lib}).status_code, 400)
        self.assertEqual(self.client.post("/api/reactions",
                                      json={"title": "错库反应", "collection_id": s_lib}).status_code, 400)
        smi_b64 = "data:text/plain;base64," + base64.b64encode(b"CCO EtOH\n").decode("ascii")
        self.assertEqual(self.client.post("/api/import/library", json={
            "name": "x.smi", "b64": smi_b64, "collection_id": r_lib}).status_code, 400)
        self.assertEqual(self.client.post("/api/batchpdf", json={
            "kind": "sample", "collection_id": r_lib}).status_code, 400)
        # 2. 检索按药剂库过滤，文本支持英文名
        q = self.client.get("/api/search", params={"q": "AuditBenzoic", "mode": "text",
                                                  "collection": s_lib}).json()["items"]
        self.assertTrue(any(x["id"] == a for x in q))
        for mode in ("text", "sub", "sim"):
            res = self.client.get("/api/search", params={
                "q": "审查" if mode == "text" else "c1ccccc1",
                "mode": mode, "collection": s_lib}).json()["items"]
            self.assertTrue(all(x["kind"] == "sample" and x["id"] == a for x in res),
                            f"{mode} 串库: {res}")
        # 3. 按库导出 SDF 不再 500
        sdf = self.client.get("/api/export/sdf", params={"collection": s_lib})
        self.assertEqual(sdf.status_code, 200, sdf.text[:200])
        self.assertIn("审查苯甲酸", sdf.text)
        self.assertNotIn("审查乙醇", sdf.text)
        # 4. 带附件发送复制（源码曾缺 os/shutil/uuid 导入导致 500）
        att = self.client.post("/api/attachments", json={
            "owner_type": "sample", "owner_id": a, "name": "audit.txt",
            "b64": "data:text/plain;base64," + base64.b64encode(b"audit-body").decode("ascii")})
        self.assertEqual(att.status_code, 200, att.text)
        self.assertEqual(self.client.post("/api/blocks", json={
            "owner_type": "sample", "owner_id": a,
            "kind": "text", "content": {"md": "审查笔记块"}}).status_code, 200)
        sent = self.client.post(f"/api/samples/{a}/send",
                           json={"target_collection_id": s_lib2})
        self.assertEqual(sent.status_code, 200, sent.text)
        new = self.client.get(f"/api/samples/{sent.json()['id']}").json()
        self.assertEqual(len(new["attachments"]), 1)
        self.assertEqual(len(new["blocks"]), 1)
        self.assertNotEqual(new["attachments"][0]["path"],
                            self.client.get(f"/api/samples/{a}").json()["attachments"][0]["path"])

    def test_reaction_library_filter_unaffected(self):
        rid = self._lib("合成路线", "reaction")
        r = self.client.post("/api/reactions", json={"title": "偶联", "collection_id": rid})
        self.assertEqual(r.status_code, 200)
        items = self.client.get(f"/api/reactions?collection={rid}").json()
        self.assertTrue(any(x["id"] == r.json()["id"] for x in items))


if __name__ == "__main__":
    unittest.main()
