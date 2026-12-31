# -*- coding: utf-8 -*-
"""暴力测试回归：坏笔记块、超大整数、FK 缺失、非法附件名、产率溢出、超长 SMILES。"""
from __future__ import annotations

import base64
import io
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-robust-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
HUGE = "9" * 32


class RobustnessFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def _reaction(self, title="鲁棒性测试反应"):
        r = self.client.post("/api/reactions", json={"title": title})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _sample(self, name="鲁棒性测试药剂"):
        r = self.client.post("/api/samples", json={"name": name})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    # ------------------------------------------------------------ 1. 畸形笔记块
    def test_malformed_block_content_never_breaks_print_or_export(self):
        cases = [
            ("chem", {"caption": ["x"], "smiles": {"a": 1}}),
            ("chem", {"smiles": ["CCO"]}),
            ("table", {"cols": 123, "rows": []}),
            ("table", {"cols": ["a"], "rows": [123]}),
            ("table", {"cols": ["a"], "rows": [None]}),
            ("text", {"md": 123}),
            ("text", {"md": ["a"]}),
            ("calc", {"expr": {"a": 1}, "result": {"b": 2}, "note": ["n"]}),
            ("step", {"title": ["t"], "time": ["2h"], "body": {"b": 1}, "done": "yes"}),
            ("weird", {"md": 42}),
        ]
        for i, (kind, content) in enumerate(cases):
            rid = self._reaction(f"鲁棒性-坏块-{i}-{kind}")
            r = self.client.post("/api/blocks", json={
                "owner_type": "reaction", "owner_id": rid,
                "kind": kind, "content": content})
            self.assertEqual(r.status_code, 200, r.text)
            for label, url in [
                ("print", f"/print/reaction/{rid}"),
                ("md", f"/api/export/record/reaction/{rid}?fmt=md"),
                ("pdf", f"/api/export/record/reaction/{rid}?fmt=pdf"),
                ("docx", f"/api/export/record/reaction/{rid}?fmt=docx"),
            ]:
                rr = self.client.get(url)
                self.assertEqual(rr.status_code, 200,
                                 f"{kind} {content!r} {label}: {rr.status_code} {rr.text[:200]}")
                if label == "pdf":
                    self.assertTrue(rr.content.startswith(b"%PDF"), f"{kind} PDF 头异常")
                if label == "docx":
                    self.assertTrue(rr.content.startswith(b"PK"), f"{kind} DOCX 头异常")
            md = self.client.get(f"/api/export/record/reaction/{rid}?fmt=md").text
            self.assertIn("## 笔记", md)
            # 详情 API 给前端的 content 也必须是安全类型（不能让 BlocksSection 白屏）
            got = self.client.get(f"/api/reactions/{rid}").json()["blocks"][0]["content"]
            if kind == "text" or kind == "weird":
                self.assertIsInstance(got.get("md", ""), str)
            elif kind == "chem":
                self.assertIsInstance(got.get("caption", ""), str)
                self.assertIsInstance(got.get("smiles", ""), str)
            elif kind == "step":
                for f in ("title", "time", "body"):
                    self.assertIsInstance(got.get(f, ""), str)
            elif kind == "calc":
                for f in ("expr", "result", "note"):
                    self.assertIsInstance(got.get(f, ""), str)
            elif kind == "table":
                self.assertIsInstance(got.get("cols", []), list)
                self.assertIsInstance(got.get("rows", []), list)
                for row in got.get("rows", []):
                    self.assertIsInstance(row, list)

    def test_malformed_blocks_do_not_break_zip_package_or_batch_pdf(self):
        rid = self._reaction("鲁棒性-打包坏块")
        self.assertEqual(self.client.post("/api/blocks", json={
            "owner_type": "reaction", "owner_id": rid, "kind": "table",
            "content": {"cols": 123, "rows": [None]}}).status_code, 200)
        r = self.client.get("/api/export/collection/1?fmt=zip")
        self.assertEqual(r.status_code, 200, r.text[:300])
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            self.assertTrue(z.namelist())
        r = self.client.post("/api/batchpdf", json={
            "kind": "reaction", "ids": [rid], "title": "鲁棒性坏块批量"})
        self.assertEqual(r.status_code, 200, r.text[:300])
        self.assertTrue(r.json().get("ok"))

    # ------------------------------------------------------------ 2. 超大整数
    def test_oversized_integers_return_4xx_not_500(self):
        self.client.post("/api/samples", json={"name": "鲁棒性-大整数载体"})
        checks = [
            ("GET", f"/api/samples/{HUGE}", None),
            ("PATCH", f"/api/samples/{HUGE}", {"name": "x"}),
            ("DELETE", f"/api/samples/{HUGE}", None),
            ("GET", f"/api/reactions/{HUGE}", None),
            ("PATCH", f"/api/reactions/{HUGE}", {"title": "x"}),
            ("DELETE", f"/api/reactions/{HUGE}", None),
            ("POST", f"/api/reactions/{HUGE}/branch", None),
            ("GET", f"/api/drawings/{HUGE}", None),
            ("PATCH", f"/api/blocks/{HUGE}", {"content": {"md": "x"}}),
            ("PATCH", f"/api/components/{HUGE}", {"role": "x"}),
            ("GET", f"/api/versions/sample/{HUGE}", None),
            ("POST", f"/api/versions/sample/{HUGE}/restore", {"which": "save"}),
            ("GET", f"/api/print/label/reaction/{HUGE}.pdf", None),
            ("GET", f"/api/sign/verify/sample/{HUGE}", None),
            ("GET", f"/api/export/record/reaction/{HUGE}?fmt=md", None),
            ("GET", f"/api/export/record/sample/{HUGE}?fmt=pdf", None),
            ("GET", "/api/reactions", {"collection": HUGE}),
        ]
        for method, path, body in checks:
            if method == "GET":
                r = self.client.get(path, params=body)
            else:
                r = self.client.request(method, path, json=body)
            self.assertLess(r.status_code, 500, f"{method} {path} -> {r.status_code} {r.text[:200]}")
            self.assertGreaterEqual(r.status_code, 400, f"{method} {path} -> {r.status_code}")
        # 典型数值字段越界
        for body in [{"name": "x", "dual_lock": int(HUGE)},
                     {"title": "x", "collection_id": int(HUGE)},
                     {"name": "x", "parent_id": int(HUGE)}]:
            r = self.client.post("/api/samples" if "name" in body else "/api/reactions", json=body)
            self.assertLess(r.status_code, 500, r.text[:200])
        r = self.client.post("/api/collections", json={"name": "x", "parent_id": int(HUGE)})
        self.assertLess(r.status_code, 500)
        # 正常请求仍可用
        self.assertEqual(self.client.get("/api/health").status_code, 200)

    # ------------------------------------------------------------ 3. 外键缺失
    def test_missing_collection_or_parent_returns_400(self):
        r = self.client.post("/api/reactions", json={"title": "缺集合", "collection_id": 99999999})
        self.assertEqual(r.status_code, 400, r.text[:200])
        rid = self._reaction("鲁棒性-改集合")
        r = self.client.patch(f"/api/reactions/{rid}", json={"collection_id": 99999999})
        self.assertEqual(r.status_code, 400, r.text[:200])
        r = self.client.post("/api/collections", json={"name": "缺父集合", "parent_id": 99999999})
        self.assertEqual(r.status_code, 400, r.text[:200])
        r = self.client.post("/api/collections", json={"name": "鲁棒性-改父集合"})
        cid = r.json()["id"]
        r = self.client.patch(f"/api/collections/{cid}", json={"parent_id": 99999999})
        self.assertEqual(r.status_code, 400, r.text[:200])

    # ------------------------------------------------------------ 4. 附件名
    def test_bad_windows_attachment_names_return_400(self):
        sid = self._sample("鲁棒性-附件名")
        b64 = base64.b64encode(b"hello").decode()
        bad_names = ["CON", "NUL", "aux.txt", "CON.txt", "a<b>c.txt",
                     "bad:name.txt", "line\nbreak.txt", ".", "..", "x" * 300]
        for name in bad_names:
            r = self.client.post("/api/attachments", json={
                "owner_type": "sample", "owner_id": sid, "name": name, "b64": b64})
            self.assertIn(r.status_code, (400, 422),
                          f"附件名 {name!r} -> {r.status_code} {r.text[:200]}")
        # 流式上传也必须在写临时文件前拒绝
        r = self.client.post(
            "/api/attachments/stream",
            data={"owner_type": "sample", "owner_id": str(sid), "name": "CON"},
            files={"file": ("CON", b"hello", "text/plain")})
        self.assertEqual(r.status_code, 400, r.text[:200])
        # 正常名与路径穿越名仍可用；穿越名只能落在附件目录内
        for name in ["正常附件.txt", "../stays-inside.txt"]:
            r = self.client.post("/api/attachments", json={
                "owner_type": "sample", "owner_id": sid, "name": name, "b64": b64})
            self.assertEqual(r.status_code, 200, f"{name!r}: {r.text[:200]}")
        detail = self.client.get(f"/api/samples/{sid}").json()
        self.assertEqual(len(detail["attachments"]), 2)
        for a in detail["attachments"]:
            self.assertNotIn("..", str(a.get("path") or ""))
            self.assertTrue(a.get("exists"))
        # 大文件授权接口也不能给保留名签发 token
        r = self.client.post("/api/attachments/authorize", json={
            "owner_type": "sample", "owner_id": sid,
            "name": "CON", "size": 64 * 1024 * 1024 + 1})
        self.assertEqual(r.status_code, 400, r.text[:200])

    # ------------------------------------------------------------ 5. 产率溢出
    def test_yield_extreme_values_return_ok_false_not_500(self):
        rid = self._reaction("鲁棒性-产率溢出")
        r = self.client.post(f"/api/reactions/{rid}/components", json={
            "role": "反应物", "label": "TINY", "equivalents": 1e-308,
            "amount": 1e-308, "unit": "g", "mw": 1e-308})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post(f"/api/reactions/{rid}/components", json={
            "role": "反应物", "label": "A", "equivalents": 1, "amount": 1,
            "unit": "g", "mw": 100})
        self.assertEqual(r.status_code, 200, r.text)
        for body in [
            {"mass_g": 1e-308, "product_mw": 1e308, "base_eq": 1e-308},
            {"mass_g": 1, "product_mw": 1e308, "base_eq": 1e-308},
            {"mass_g": 1e308, "product_mw": 1e-308, "base_eq": 1e308},
            {"mass_g": 1, "product_mw": 100, "base_eq": 0},
            {"mass_g": 1, "product_mw": 100, "base_eq": -1},
        ]:
            r = self.client.post(f"/api/reactions/{rid}/yield", json=body)
            self.assertLess(r.status_code, 500, f"{body} -> {r.status_code} {r.text[:200]}")
            if r.status_code == 200:
                self.assertFalse(r.json().get("ok"), f"{body} 应返回 ok=false: {r.json()}")
        # 正常计算不受影响
        r = self.client.post(f"/api/reactions/{rid}/yield", json={
            "mass_g": 0.5, "product_mw": 100, "base_eq": 1})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json().get("ok"))

    # ------------------------------------------------------------ 6. 超长 SMILES
    def test_long_smiles_rejected_and_normal_structure_still_works(self):
        long_smi = "C" * 2000
        r = self.client.post("/api/samples", json={"name": "超长结构", "smiles": long_smi})
        self.assertEqual(r.status_code, 400, r.text[:200])
        self.assertIn("SMILES 过长", r.json().get("detail", ""))
        r = self.client.post("/api/samples", json={"name": "正常短结构", "smiles": "CCO"})
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        self.assertEqual(self.client.patch(f"/api/samples/{sid}",
                                           json={"smiles": long_smi}).status_code, 400)
        self.assertEqual(self.client.post(f"/api/samples/{sid}/structure",
                                          json={"source": long_smi}).status_code, 400)
        rec = self.client.get(f"/api/samples/{sid}").json()["record"]
        self.assertEqual(rec["smiles"], "CCO")
        self.assertEqual(rec["formula"], "C2H6O")
        # 直接调用结构解析也同样拦截（包括 import/resolve-cas 路径）
        from fastapi import HTTPException
        from app.service import src_import, structure_fields
        with self.assertRaises(HTTPException) as ctx:
            structure_fields(src_import("chem"), long_smi)
        self.assertEqual(ctx.exception.status_code, 400)
        # 正常 molfile 不被 1000 字符 SMILES 上限误伤
        from rdkit import Chem
        from rdkit.Chem import AllChem
        m = Chem.MolFromSmiles("CCO")
        AllChem.Compute2DCoords(m)
        block = Chem.MolToMolBlock(m)
        fields = structure_fields(src_import("chem"), block)
        self.assertEqual(fields["formula"], "C2H6O")


if __name__ == "__main__":
    unittest.main()
