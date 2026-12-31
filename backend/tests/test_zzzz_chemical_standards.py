# -*- coding: utf-8 -*-
"""GB 30000 / 危化品目录 / GB/T 37885 / ORD 对照标准品 / InChIKey 回归。"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-standards-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import sign_api  # noqa: E402
from app.main import app  # noqa: E402
from app.service import src_import  # noqa: E402

cs = src_import("chemical_standards")
rr = src_import("reaction_roles")
rx = src_import("recexport")
stoich = src_import("stoich")
Store = src_import("store").Store


class ChemicalStandardsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_gb37885_categories_and_code_validation(self):
        self.assertEqual(len(cs.GB37885_CATEGORIES), 10)
        self.assertEqual([c for _, c in cs.GB37885_CATEGORIES],
                         list("ABCDEFGHIQ"))
        for name, prefix in cs.GB37885_CATEGORIES:
            self.assertIn(name, rr.SAMPLE_MAIN_CATEGORIES)
            self.assertEqual(cs.normalize_category_code(prefix + "0302", name),
                             prefix + "0302")
            self.assertEqual(cs.normalize_category_code(prefix + "9900", name),
                             prefix + "9900")
        with self.assertRaises(ValueError):
            cs.normalize_category_code("B0302", "基础无机化学试剂")
        with self.assertRaises(ValueError):
            cs.normalize_category_code("B302", "基础有机化学试剂")
        # 旧 9 类名称仍可解析，高纯/专用试剂允许 C / I
        self.assertEqual(cs.normalize_category_code("I0100", "高纯/专用试剂"), "I0100")
        self.assertEqual(cs.normalize_category_code("C0100", "高纯/专用试剂"), "C0100")

    def test_ghs_codes_and_hazard_list_no(self):
        self.assertEqual(cs.normalize_ghs_codes(" h225, H315, h225 "), "H225,H315")
        self.assertIn("H225", cs.GHS_H_CODES)
        self.assertIn("高度易燃液体和蒸气", cs.format_ghs_codes("H225,H315"))
        self.assertEqual(cs.normalize_hazard_list_no(" 2626 "), "2626")
        with self.assertRaises(ValueError):
            cs.normalize_ghs_codes("H22")
        with self.assertRaises(ValueError):
            cs.normalize_hazard_list_no("ABC")

    def test_sample_api_new_fields_and_inchikey(self):
        r = self.client.post("/api/samples", json={
            "name": "__std_test__", "smiles": "CCO",
            "roles": "基础有机化学试剂,碱",
            "category_code": "b0302",
            "ghs_signal": "危险", "ghs_codes": "h225,h315",
            "hazard_list_no": "2626",
        })
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        try:
            d = self.client.get(f"/api/samples/{sid}").json()["record"]
            self.assertEqual(d["category_code"], "B0302")
            self.assertEqual(d["ghs_signal"], "危险")
            self.assertEqual(d["ghs_codes"], "H225,H315")
            self.assertEqual(d["hazard_list_no"], "2626")
            self.assertEqual(d["inchikey"], "LFQSCWFLJHTTHZ-UHFFFAOYSA-N")

            bad = self.client.patch(f"/api/samples/{sid}", json={"category_code": "A0302"})
            self.assertEqual(bad.status_code, 400)
            bad2 = self.client.patch(f"/api/samples/{sid}", json={"ghs_codes": "H22"})
            self.assertEqual(bad2.status_code, 400)
            self.client.patch(f"/api/samples/{sid}", json={"smiles": ""})
            self.assertFalse(self.client.get(f"/api/samples/{sid}").json()["record"]["inchikey"])
        finally:
            self.client.delete(f"/api/samples/{sid}")

    def test_new_columns_do_not_change_signature_hash(self):
        r = self.client.post("/api/samples", json={"name": "__sig_test__", "smiles": "CCO"})
        sid = r.json()["id"]
        try:
            c = sqlite3.connect(os.environ["ELN_DB"])
            c.row_factory = sqlite3.Row
            c.execute("UPDATE samples SET category_code='B0302', ghs_signal='危险', "
                      "ghs_codes='H225', hazard_list_no='2626', inchikey='X' WHERE id=?",
                      (sid,))
            c.commit()
            legacy_before = sign_api._content_hash(c, "sample", sid, legacy_metadata=True)
            before = sign_api._content_hash(c, "sample", sid)
            c.execute("UPDATE samples SET category_code=NULL, ghs_signal=NULL, "
                      "ghs_codes=NULL, hazard_list_no=NULL, inchikey=NULL WHERE id=?",
                      (sid,))
            c.commit()
            after = sign_api._content_hash(c, "sample", sid)
            legacy_after = sign_api._content_hash(c, "sample", sid, legacy_metadata=True)
            c.close()
            # v1（旧签名方案）剔除这些后加的元数据；v2（新签名）必须覆盖它们
            self.assertEqual(legacy_before, legacy_after)
            self.assertNotEqual(before, after)
        finally:
            self.client.delete(f"/api/samples/{sid}")

    def test_authentic_standard_role_and_export(self):
        self.assertIn("对照标准品", rr.INPUT_ROLES)
        self.assertIn("对照标准品", rr.NON_STOICH_ROLES)
        self.assertNotIn("对照标准品", rr.BASE_ROLES)
        self.assertNotIn("对照标准品", rr.REACTIVE_ROLES)
        self.assertIsNone(stoich.eff_eq({"role": "对照标准品"}))
        r = self.client.post("/api/reactions", json={"title": "__auth_std__"})
        rid = r.json()["id"]
        try:
            self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "对照标准品", "label": "对照品 A", "amount": 5.0, "unit": "mg",
            })
            from app.service import open_store
            with open_store() as (st, _):
                page = rx.gather(st, "reaction", rid)
            self.assertIsNotNone(page)
            self.assertIn("对照标准品", str(page["comps"]))
        finally:
            self.client.delete(f"/api/reactions/{rid}")


if __name__ == "__main__":
    unittest.main()
