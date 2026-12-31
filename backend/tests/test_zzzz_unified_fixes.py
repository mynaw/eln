# -*- coding: utf-8 -*-
"""2026-12-29 审查统一修复回归：
- 版本恢复不再丢 functions / is_desired_product / impurity_class
- 另存分支复制全部组分内容列
- ISA-Tab / AnIML：sample 路径可导出、列数对齐、SMILES 列不写自由文本名称
- 药剂库导入：gmp_starting_material 解析为 0/1，ich_solvent_class 走词表校验
- 新签名（v2）覆盖 ORD/ICH/分类字段；旧签名（v1）仍可校验
"""
from __future__ import annotations

import base64
import csv
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-unified-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import library_import, sign_api  # noqa: E402
from app.main import app  # noqa: E402


class UnifiedFixesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    # ---------------------------------------------------------------- helpers
    def _new_reaction(self, title: str, **kw) -> int:
        r = self.client.post("/api/reactions", json={"title": title, **kw})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _new_sample(self, name: str, **kw) -> int:
        r = self.client.post("/api/samples", json={"name": name, **kw})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def _db(self) -> sqlite3.Connection:
        c = sqlite3.connect(os.environ["ELN_DB"])
        c.row_factory = sqlite3.Row
        return c

    def _cleanup_record(self, conn, kind: str, oid: int):
        """直接清掉测试模拟签名/锁定留下的记录，避免失败路径污染共享测试库。"""
        table = "samples" if kind == "sample" else "reactions"
        try:
            conn.execute("DELETE FROM record_signatures WHERE owner_type=? AND owner_id=?",
                         (kind, oid))
            conn.execute(f"DELETE FROM {table} WHERE id=?", (oid,))
            conn.commit()
        except sqlite3.Error:
            conn.rollback()

    # ---------------------------------------------------------------- H1
    def test_restore_snapshot_keeps_new_component_fields(self):
        rid = self._new_reaction("__unified_restore__")
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "副产物", "label": "__unified_imp__",
                "functions": ["氧化剂", "酸"], "impurity_class": "有机杂质(Q3A)",
                "is_desired_product": 0,
            })
            self.assertEqual(r.status_code, 200, r.text)
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "产物", "label": "__unified_prod__", "is_desired_product": 1,
            })
            self.assertEqual(r.status_code, 200, r.text)
            # PATCH 自动生成“改前”save 快照（此时两条组分均已在快照里）
            r = self.client.patch(f"/api/reactions/{rid}", json={"title": "__unified_restore_changed__"})
            self.assertEqual(r.status_code, 200, r.text)
            r = self.client.post(f"/api/versions/reaction/{rid}/restore", json={"which": "save"})
            self.assertEqual(r.status_code, 200, r.text)
            comps = {c["label"]: c for c in self.client.get(f"/api/reactions/{rid}").json()["comps"]}
            imp = comps["__unified_imp__"]
            self.assertEqual(imp["function_tags"], ["氧化剂", "酸"])
            self.assertEqual(imp["impurity_class"], "有机杂质(Q3A)")
            self.assertEqual(imp["is_desired_product"], 0)
            self.assertEqual(comps["__unified_prod__"]["is_desired_product"], 1)
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    # ---------------------------------------------------------------- M1
    def test_branch_copies_all_component_fields(self):
        rid = self._new_reaction("__unified_branch_src__")
        bid = None
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "副产物", "label": "__unified_branch_comp__",
                "functions": ["酸", "催化剂"], "impurity_class": "有机杂质(Q3A)",
                "is_desired_product": 1, "equivalents": 1.5, "amount": 2.0, "unit": "g",
            })
            self.assertEqual(r.status_code, 200, r.text)
            r = self.client.post(f"/api/reactions/{rid}/branch")
            self.assertEqual(r.status_code, 200, r.text)
            bid = r.json()["id"]
            src = self.client.get(f"/api/reactions/{rid}").json()["comps"][0]
            dst = self.client.get(f"/api/reactions/{bid}").json()["comps"][0]
            for key in ("role", "function_tags", "impurity_class", "is_desired_product",
                        "sample_id", "equivalents", "amount", "unit", "label", "source"):
                self.assertEqual(dst.get(key), src.get(key), f"分支组分丢字段：{key}")
        finally:
            if bid is not None:
                self.client.delete(f"/api/reactions/{bid}")
            self.client.delete(f"/api/reactions/{rid}")

    # ---------------------------------------------------------------- H2/M5
    def _isa_tables(self, kind: str, oid: int) -> dict[str, list[list[str]]]:
        r = self.client.post("/api/export/save", json={"fmt": "isa", "kind": kind, "oid": oid})
        self.assertEqual(r.status_code, 200, r.text)
        path = Path(r.json()["path"])
        try:
            with zipfile.ZipFile(path) as zf:
                return {n: list(csv.reader(io.StringIO(zf.read(n).decode("utf-8")),
                                           delimiter="\t"))
                        for n in zf.namelist()}
        finally:
            path.unlink(missing_ok=True)

    def test_isa_export_sample_ok_and_columns_aligned(self):
        sid = self._new_sample("__unified_isa_sample__", smiles="CCO",
                               amount=2.5, unit="g", ich_solvent_class="Class 3")
        try:
            tables = self._isa_tables("sample", sid)
            self.assertEqual({Path(n).name for n in tables},
                             {"i_Investigation.txt",
                              "s_ELN2-SAMPLE-%d-STUDY.txt" % sid,
                              "a_ELN2-SAMPLE-%d-ASSAY.txt" % sid})
            for name in tables:
                if name.startswith("i_"):
                    continue
                rows = tables[name]
                self.assertGreaterEqual(len(rows), 2, name)
                for i, row in enumerate(rows):
                    self.assertEqual(len(row), len(rows[0]),
                                     f"{name} 第 {i + 1} 行列数 {len(row)} != 表头 {len(rows[0])}")
            assay = next(v for k, v in tables.items() if k.startswith("a_"))
            head = assay[0]
            row = assay[1]
            self.assertEqual(row[head.index("Parameter Value[Amount]")], "2.5")
            self.assertEqual(row[head.index("Parameter Value[Unit]")], "g")
            study = next(v for k, v in tables.items() if k.startswith("s_"))
            self.assertEqual(study[1][study[0].index("Characteristics[SMILES]")], "CCO")
        finally:
            self.client.delete(f"/api/samples/{sid}")

    def test_isa_export_reaction_columns_and_smiles_not_label(self):
        sid = self._new_sample("__unified_isa_linked__", smiles="CCO")
        rid = self._new_reaction("__unified_isa_rxn__", conditions="80 C",
                                 reaction_type_class="还原反应", reaction_type="加氢",
                                 setup="N2", workups="extract", outcomes="90%")
        try:
            for body in ({"role": "反应物", "label": "DCM", "amount": 10.0, "unit": "mL"},
                         {"role": "产物", "sample_id": sid, "amount": 1.25, "unit": "g"}):
                r = self.client.post(f"/api/reactions/{rid}/components", json=body)
                self.assertEqual(r.status_code, 200, r.text)
            tables = self._isa_tables("reaction", rid)
            for name, rows in tables.items():
                if name.startswith("i_"):
                    continue
                for i, row in enumerate(rows):
                    self.assertEqual(len(row), len(rows[0]),
                                     f"{name} 第 {i + 1} 行列数 != 表头")
            assay = next(v for k, v in tables.items() if k.startswith("a_"))
            head = assay[0]
            self.assertEqual(assay[1][head.index("Parameter Value[Conditions]")], "80 C")
            self.assertEqual(assay[1][head.index("Parameter Value[RXNO Class]")], "还原反应")
            study = next(v for k, v in tables.items() if k.startswith("s_"))
            shead = study[0]
            by_name = {r[shead.index("Sample Name")]: r for r in study[1:]}
            self.assertEqual(by_name["DCM"][shead.index("Characteristics[SMILES]")], "")
            self.assertEqual(by_name["__unified_isa_linked__"]
                             [shead.index("Characteristics[SMILES]")], "CCO")
            # DCM 是自由名称不是结构，不能进入 SMILES 列；其用量/单位在正确列
            dcm_assay = next(r for r in assay[1:] if r[head.index("Sample Name")] == "DCM")
            self.assertEqual(dcm_assay[head.index("Parameter Value[Amount]")], "10.0")
            self.assertEqual(dcm_assay[head.index("Parameter Value[Unit]")], "mL")
            self.assertTrue(any(r[head.index("Parameter Value[Amount]")] == "1.25"
                                for r in assay[1:]))
            # AnIML 同规则
            r = self.client.post("/api/export/save", json={"fmt": "animl", "kind": "reaction", "oid": rid})
            self.assertEqual(r.status_code, 200, r.text)
            apath = Path(r.json()["path"])
            try:
                import xml.etree.ElementTree as ET
                root = ET.parse(apath).getroot()
                ns = {"a": "urn:org:astm:animl:schema:core:draft:0.90"}
                vals = {}
                for smp in root.findall(".//a:Sample", ns):
                    p = smp.find(".//a:Parameter[@name='SMILES']/a:S", ns)
                    vals[smp.get("name")] = p.text if p is not None else None
                self.assertNotIn("DCM", (vals.get("DCM") or ""))
                self.assertIsNone(vals.get("DCM"))
                self.assertEqual(vals.get("__unified_isa_linked__"), "CCO")
            finally:
                apath.unlink(missing_ok=True)
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")

    # ---------------------------------------------------------------- M2
    def test_library_import_parses_and_validates_new_fields(self):
        for text, want in (("是", 1), ("否", 0), ("1", 1), ("0", 0),
                           ("true", 1), ("false", 0)):
            row = library_import.map_row(
                {"名称": "A", "SMILES": "CCO", "gmp起点": text, "残留溶剂类别": "Class 3"}, 1)
            self.assertIs(row["gmp_starting_material"], want, text)
            self.assertIsInstance(row["gmp_starting_material"], int)
            self.assertEqual(row["ich_solvent_class"], "Class 3")
        with self.assertRaises(ValueError):
            library_import.map_row({"名称": "A", "SMILES": "CCO", "残留溶剂类别": "Class 9"}, 1)

        csv_text = ("名称,SMILES,残留溶剂类别,gmp起点\n"
                    "__unified_import__,CCO,Class 3,是\n")
        r = self.client.post("/api/import/library", json={
            "name": "unified.csv",
            "b64": base64.b64encode(csv_text.encode("utf-8")).decode(),
        })
        self.assertEqual(r.status_code, 200, r.text)
        items = self.client.get("/api/samples?collection=all&q=__unified_import__").json()
        items = items if isinstance(items, list) else items.get("items", [])
        self.assertEqual(len(items), 1)
        sid = items[0]["id"]
        try:
            rec = self.client.get(f"/api/samples/{sid}").json()["record"]
            self.assertEqual(rec["ich_solvent_class"], "Class 3")
            self.assertEqual(rec["gmp_starting_material"], 1)
            self.assertIsInstance(rec["gmp_starting_material"], int)
            # 模拟编辑弹窗原样保存（checkbox 状态 === 1）不会被清零
            r = self.client.patch(f"/api/samples/{sid}",
                                  json={"gmp_starting_material": rec["gmp_starting_material"]})
            self.assertEqual(r.status_code, 200, r.text)
            rec = self.client.get(f"/api/samples/{sid}").json()["record"]
            self.assertEqual(rec["gmp_starting_material"], 1)
        finally:
            self.client.delete(f"/api/samples/{sid}")

        bad_text = "名称,SMILES,残留溶剂类别\n__unified_bad_import__,CCO,Class 9\n"
        r = self.client.post("/api/import/library", json={
            "name": "unified_bad.csv",
            "b64": base64.b64encode(bad_text.encode("utf-8")).decode(),
        })
        self.assertEqual(r.status_code, 400, r.text)
        items = self.client.get("/api/samples?collection=all&q=__unified_bad_import__").json()
        self.assertEqual(items, [])

    # ---------------------------------------------------------------- M3
    def test_new_signatures_cover_new_fields(self):
        rid = self._new_reaction("__unified_sigv2__", setup="N2", workups="extract",
                                 outcomes="90%", reaction_type_class="还原反应",
                                 reaction_type="加氢")
        sid = None
        conn = self._db()
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "副产物", "label": "__unified_sig_comp__",
                "functions": ["酸"], "impurity_class": "有机杂质(Q3A)",
            })
            self.assertEqual(r.status_code, 200, r.text)
            cid = r.json()["id"]
            # 用 v2 哈希模拟一条“新签名”
            h = sign_api._content_hash(conn, "reaction", rid)
            conn.execute(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status) VALUES(?,?,?,?,?,?)",
                ("reaction", rid, "audit", "2026-12-29T00:00:00+08:00", h, "signed"))
            conn.execute("UPDATE reactions SET locked=1, locked_at=? WHERE id=?",
                         ("2026-12-29T00:00:00+08:00", rid))
            conn.commit()
            got = self.client.get(f"/api/sign/verify/reaction/{rid}").json()
            self.assertTrue(got["signed"])
            self.assertTrue(got["match"], got)

            tamper = [
                (f"UPDATE reactions SET setup='TAMPERED' WHERE id='{rid}'",
                 f"UPDATE reactions SET setup='N2' WHERE id='{rid}'"),
                (f"UPDATE reactions SET workups='TAMPERED' WHERE id='{rid}'",
                 f"UPDATE reactions SET workups='extract' WHERE id='{rid}'"),
                (f"UPDATE reactions SET outcomes='TAMPERED' WHERE id='{rid}'",
                 f"UPDATE reactions SET outcomes='90%' WHERE id='{rid}'"),
                (f"UPDATE reactions SET reaction_type_class='氧化反应' WHERE id='{rid}'",
                 f"UPDATE reactions SET reaction_type_class='还原反应' WHERE id='{rid}'"),
                (f"UPDATE reactions SET reaction_type='TAMPERED' WHERE id='{rid}'",
                 f"UPDATE reactions SET reaction_type='加氢' WHERE id='{rid}'"),
                (f"UPDATE reaction_components SET functions='碱' WHERE id='{cid}'",
                 f"UPDATE reaction_components SET functions='酸' WHERE id='{cid}'"),
                (f"UPDATE reaction_components SET impurity_class='无机杂质(Q3A)' WHERE id='{cid}'",
                 f"UPDATE reaction_components SET impurity_class='有机杂质(Q3A)' WHERE id='{cid}'"),
                (f"UPDATE reaction_components SET is_desired_product=1 WHERE id='{cid}'",
                 f"UPDATE reaction_components SET is_desired_product=0 WHERE id='{cid}'"),
            ]
            for bad_sql, good_sql in tamper:
                conn.execute(bad_sql)
                conn.commit()
                got = self.client.get(f"/api/sign/verify/reaction/{rid}").json()
                self.assertFalse(got["match"], f"新签名未覆盖：{bad_sql}")
                conn.execute(good_sql)
                conn.commit()
                got = self.client.get(f"/api/sign/verify/reaction/{rid}").json()
                self.assertTrue(got["match"], f"改回后应恢复匹配：{good_sql}")

            # 药剂的新签名覆盖 ICH Q3C 分级 / GMP 起点（以及之前的 GHS 字段）
            sid = self._new_sample("__unified_sig_sample__",
                                   ich_solvent_class="Class 3", gmp_starting_material=1,
                                   ghs_signal="危险", ghs_codes="H225")
            h = sign_api._content_hash(conn, "sample", sid)
            conn.execute(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status) VALUES(?,?,?,?,?,?)",
                ("sample", sid, "audit", "2026-12-29T00:00:00+08:00", h, "signed"))
            conn.execute("UPDATE samples SET locked=1, locked_at=? WHERE id=?",
                         ("2026-12-29T00:00:00+08:00", sid))
            conn.commit()
            self.assertTrue(self.client.get(f"/api/sign/verify/sample/{sid}").json()["match"])
            for bad_sql, good_sql in (
                (f"UPDATE samples SET ich_solvent_class='Class 1' WHERE id='{sid}'",
                 f"UPDATE samples SET ich_solvent_class='Class 3' WHERE id='{sid}'"),
                (f"UPDATE samples SET gmp_starting_material=0 WHERE id='{sid}'",
                 f"UPDATE samples SET gmp_starting_material=1 WHERE id='{sid}'"),
                (f"UPDATE samples SET ghs_codes='H319' WHERE id='{sid}'",
                 f"UPDATE samples SET ghs_codes='H225' WHERE id='{sid}'"),
            ):
                conn.execute(bad_sql)
                conn.commit()
                self.assertFalse(self.client.get(f"/api/sign/verify/sample/{sid}").json()["match"],
                                 bad_sql)
                conn.execute(good_sql)
                conn.commit()
                self.assertTrue(self.client.get(f"/api/sign/verify/sample/{sid}").json()["match"])
        finally:
            self._cleanup_record(conn, "reaction", rid)
            if sid is not None:
                self._cleanup_record(conn, "sample", sid)
            conn.close()

    def test_legacy_signature_still_verifies(self):
        """迁移前的旧签名（v1 字段集合）在升级后仍应按历史规则 match=True。"""
        rid = self._new_reaction("__unified_legacy_sig__", setup="N2", outcomes="90%")
        conn = self._db()
        try:
            h1 = sign_api._content_hash(conn, "reaction", rid, legacy_metadata=True)
            h2 = sign_api._content_hash(conn, "reaction", rid)
            self.assertNotEqual(h1, h2)
            conn.execute(
                "INSERT INTO record_signatures(owner_type,owner_id,signer,signed_at,"
                "content_hash,status) VALUES(?,?,?,?,?,?)",
                ("reaction", rid, "legacy", "2026-12-28T00:00:00+08:00", h1, "signed"))
            conn.execute("UPDATE reactions SET locked=1, locked_at=? WHERE id=?",
                         ("2026-12-28T00:00:00+08:00", rid))
            conn.commit()
            got = self.client.get(f"/api/sign/verify/reaction/{rid}").json()
            self.assertTrue(got["signed"])
            self.assertTrue(got["match"], got)
            self.assertEqual(got["hash_scheme"], "legacy-v1")
        finally:
            self._cleanup_record(conn, "reaction", rid)
            conn.close()

    # ---------------------------------------------------------------- L2
    def test_batchpdf_success_removes_tempdir(self):
        """批量 PDF 成功路径也必须清掉临时目录（之前 return 前不清理，每次漏一份）。"""
        sid = self._new_sample("__unified_batch_src__", smiles="CCO")
        try:
            before = set(Path(tempfile.gettempdir()).glob("eln2-batchpdf-*"))
            r = self.client.post("/api/batchpdf", json={
                "kind": "sample", "ids": [sid], "title": "__unified_batch__",
            })
            self.assertEqual(r.status_code, 200, r.text)
            self.assertGreaterEqual(r.json().get("count", 0), 1)
            after = set(Path(tempfile.gettempdir()).glob("eln2-batchpdf-*"))
            self.assertEqual(after - before, set())
        finally:
            self.client.delete(f"/api/samples/{sid}")


if __name__ == "__main__":
    unittest.main()
