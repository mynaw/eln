# -*- coding: utf-8 -*-
"""ORD 剩余字段 / ChEMU / ICH Q3A-Q3C-Q7 / CASREACT 码 / RXNO / ISA-Tab / AnIML 回归。"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-std2-"))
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

rr = src_import("reaction_roles")
cs = src_import("chemical_standards")
isa = src_import("isa_export")


class StandardsBatch2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_vocabularies(self):
        self.assertEqual(len(cs.RXNO_CLASSES), 12)
        self.assertIn("副作用产物", rr.OUTPUT_ROLES)
        self.assertIn("碳-碳键形成", [x[0] for x in cs.RXNO_CLASSES])
        self.assertEqual(rr.expand_role_code("RCT"), ("起始物料", "反应物"))
        self.assertEqual(rr.expand_role_code("/RRT"), ("起始物料", "反应物", "试剂"))
        self.assertNotIn("产物", rr.expand_role_code("/NPRO"))
        self.assertIn("副产物", rr.expand_role_code("PRO"))
        with self.assertRaises(ValueError):
            rr.expand_role_code("BAD")
        self.assertEqual(rr.casreact_code("试剂"), "RGT")
        self.assertEqual(rr.casreact_code("后处理"), "")

    def test_ord_ich_rxno_via_api(self):
        sr = self.client.post("/api/samples", json={
            "name": "__std2_sample__", "smiles": "CCO",
            "ich_solvent_class": "Class 3", "gmp_starting_material": 1,
        })
        self.assertEqual(sr.status_code, 200, sr.text)
        sid = sr.json()["id"]
        rrsp = self.client.post("/api/reactions", json={
            "title": "__std2_reaction__",
            "reaction_type_class": "碳-碳键形成",
            "reaction_type": "Suzuki 偶联",
            "setup": "氮气、100 mL 三口瓶",
            "workups": "乙酸乙酯萃取、MgSO4 干燥",
            "outcomes": "转化率 95%",
        })
        self.assertEqual(rrsp.status_code, 200, rrsp.text)
        rid = rrsp.json()["id"]
        try:
            d = self.client.get(f"/api/reactions/{rid}").json()
            rec = d["record"]
            self.assertEqual(rec["reaction_type_class"], "碳-碳键形成")
            self.assertEqual(rec["setup"], "氮气、100 mL 三口瓶")
            self.assertEqual(rec["workups"], "乙酸乙酯萃取、MgSO4 干燥")
            self.assertEqual(rec["outcomes"], "转化率 95%")
            c1 = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "产物", "label": "目标 A", "mw": 100.0,
            }).json()["id"]
            c2 = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "副作用产物", "label": "杂质 B", "impurity_class": "有机杂质(Q3A)",
            }).json()["id"]
            d2 = self.client.get(f"/api/reactions/{rid}").json()["comps"]
            by_id = {c["id"]: c for c in d2}
            self.assertEqual(by_id[c1]["is_desired_product"], 1)
            self.assertEqual(by_id[c1]["casreact_code"], "PRO")
            self.assertEqual(by_id[c2]["casreact_code"], "PRO")
            self.assertEqual(by_id[c2]["impurity_class"], "有机杂质(Q3A)")
            self.assertEqual(by_id[c2]["is_desired_product"], 0)
            bad = self.client.patch(f"/api/components/{c2}", json={"impurity_class": "未知"})
            self.assertEqual(bad.status_code, 400)
            bad2 = self.client.patch(f"/api/reactions/{rid}", json={"reaction_type_class": "乱填"})
            self.assertEqual(bad2.status_code, 400)
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")

    def test_casreact_role_code_filter(self):
        r = self.client.post("/api/reactions", json={"title": "__casreact_filter__"})
        rid = r.json()["id"]
        try:
            self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "试剂", "label": "吡啶",
            })
            self.assertEqual(self.client.get("/api/reactions?role_code=RGT").status_code, 200)
            got = {x["id"] for x in self.client.get("/api/reactions?role_code=RGT").json()}
            self.assertIn(rid, got)
            self.assertNotIn(rid, {x["id"] for x in self.client.get("/api/reactions?role_code=SOL").json()})
            self.assertEqual(self.client.get("/api/reactions?role_code=RRT").status_code, 200)
            self.assertEqual(self.client.get("/api/reactions?role_code=BAD").status_code, 400)
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_isa_tab_and_animl_export(self):
        r = self.client.post("/api/reactions", json={
            "title": "__isa_animl__", "reaction_type_class": "还原反应",
        })
        rid = r.json()["id"]
        try:
            self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "反应物", "label": "CCO",
            })
            for fmt, ext in (("isa", ".isa.zip"), ("animl", ".animl.xml")):
                res = self.client.post("/api/export/save", json={
                    "fmt": fmt, "kind": "reaction", "oid": rid,
                })
                self.assertEqual(res.status_code, 200, res.text)
                path = Path(res.json()["path"])
                self.assertTrue(path.name.endswith(ext))
                if fmt == "isa":
                    with zipfile.ZipFile(path) as zf:
                        names = zf.namelist()
                        self.assertEqual(len(names), 3)
                        self.assertIn("i_Investigation.txt", names)
                        self.assertIn("STUDY IDENTIFIER", zf.read(names[0]).decode("utf-8"))
                        assay = [n for n in names if n.startswith("a_")][0]
                        self.assertIn("还原反应", zf.read(assay).decode("utf-8"))
                else:
                    root = ET.parse(path).getroot()
                    self.assertTrue(root.tag.endswith("AnIML"))
                    self.assertTrue(any(e.tag.endswith("SampleSet") for e in root))
                    self.assertTrue(any(e.tag.endswith("ExperimentStepSet") for e in root))
                path.unlink(missing_ok=True)
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_new_columns_do_not_change_reaction_signature(self):
        r = self.client.post("/api/reactions", json={"title": "__sig2__"})
        rid = r.json()["id"]
        try:
            c = sqlite3.connect(os.environ["ELN_DB"])
            c.row_factory = sqlite3.Row
            c.execute("UPDATE reactions SET setup='A', workups='B', outcomes='C', "
                      "reaction_type_class='还原反应', reaction_type='X' WHERE id=?", (rid,))
            c.commit()
            h1 = sign_api._content_hash(c, "reaction", rid)
            h1_legacy = sign_api._content_hash(c, "reaction", rid, legacy_metadata=True)
            c.execute("UPDATE reactions SET setup=NULL, workups=NULL, outcomes=NULL, "
                      "reaction_type_class=NULL, reaction_type=NULL WHERE id=?", (rid,))
            c.commit()
            h2 = sign_api._content_hash(c, "reaction", rid)
            h2_legacy = sign_api._content_hash(c, "reaction", rid, legacy_metadata=True)
            c.close()
            # v1 旧签名不受影响；v2 新签名必须覆盖 ORD/RXNO 字段
            self.assertEqual(h1_legacy, h2_legacy)
            self.assertNotEqual(h1, h2)
        finally:
            self.client.delete(f"/api/reactions/{rid}")


if __name__ == "__main__":
    unittest.main()
