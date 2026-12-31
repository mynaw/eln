# -*- coding: utf-8 -*-
"""三段反应式 SMILES（反应物>试剂>产物，Ketcher 常带 * 占位）的兼容回归。"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-scheme-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.service import src_import  # noqa: E402


class SchemeThreePartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.rx = src_import("recexport")

    def test_split_rxn_accepts_three_part(self):
        self.assertEqual(self.rx._split_rxn("CCO>*>CC=O"), ("CCO", "CC=O"))
        self.assertEqual(self.rx._split_rxn("CCO>NaBH4>CC=O"), ("CCO", "CC=O"))
        self.assertEqual(self.rx._split_rxn("CCO>>CC=O"), ("CCO", "CC=O"))
        self.assertEqual(self.rx._split_rxn("CCO"), ("CCO", ""))
        self.assertEqual(self.rx._split_rxn(""), ("", ""))

    def test_from_scheme_skips_star_and_cleans_stale_star(self):
        r = self.client.post("/api/reactions", json={"title": "__scheme_3part_test__"})
        self.assertEqual(r.status_code, 200)
        rid = r.json()["id"]
        try:
            r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                 json={"smiles": "CCOC(=O)c1ccccc1>*>NC(=O)c1ccccc1"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["added"], 2)
            d = self.client.get(f"/api/reactions/{rid}").json()
            self.assertEqual([c["role"] for c in d["comps"]], ["反应物", "产物"])
            self.assertTrue(all(c["label_is_smiles"] for c in d["comps"]))
            # 模拟旧版本留下的 source=scheme 的 * 占位行：重新同步应被清理
            con = sqlite3.connect(os.environ["ELN_DB"])
            con.execute(
                "INSERT INTO reaction_components(reaction_id, role, label, mw, source) "
                "VALUES (?,?,?,?,?)", (rid, "试剂", "*", 0.0, "scheme"))
            con.commit()
            con.close()
            r = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                 json={"smiles": "CCOC(=O)c1ccccc1>*>NC(=O)c1ccccc1"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["removed"], 1)
            d = self.client.get(f"/api/reactions/{rid}").json()
            self.assertEqual([c["role"] for c in d["comps"]], ["反应物", "产物"])
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_edit_scheme_does_not_duplicate_manual_named_components(self):
        """手动把自动组分改名（如 7-62 / 7-63）后，再编辑保存反应式不应重复生成组分。"""
        rxn = "CCOC(=O)c1ccccc1>>NC(=O)c1ccccc1"
        r = self.client.post("/api/reactions", json={"title": "__scheme_dedup__"})
        rid = r.json()["id"]
        try:
            self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                             json={"smiles": rxn})
            con = sqlite3.connect(os.environ["ELN_DB"])
            con.execute(
                "UPDATE reaction_components SET label='7-62', source=NULL, unit='g' "
                "WHERE reaction_id=? AND role='反应物'", (rid,))
            con.execute(
                "UPDATE reaction_components SET label='7-63', source=NULL, unit='g' "
                "WHERE reaction_id=? AND role='产物'", (rid,))
            con.commit()
            con.close()
            res = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                   json={"smiles": rxn})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["added"], 0)
            d = self.client.get(f"/api/reactions/{rid}").json()
            self.assertEqual([c["label"] for c in d["comps"]], ["7-62", "7-63"])
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_plain_manual_components_without_mw_bind_by_order(self):
        """手填编号没填摩尔质量也没关联结构时，按同角色数量一致有序回填、不重复建组分。"""
        rxn = "CCOC(=O)c1ccccc1.CCO>>NC(=O)c1ccccc1"
        r = self.client.post("/api/reactions", json={"title": "__scheme_plain_bind__"})
        rid = r.json()["id"]
        try:
            for code in ("7-48", "7-49"):
                res = self.client.post(f"/api/reactions/{rid}/components",
                                       json={"role": "反应物", "label": code})
                self.assertEqual(res.status_code, 200, res.text)
            res = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                   json={"smiles": rxn})
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["added"], 1)       # 只补产物，不再重复建两个反应物
            self.assertEqual(body["removed"], 0)
            self.assertEqual(len(body["matched_by_order"]), 2)
            self.assertEqual([m["ref_code"] for m in body["matched_by_order"]], ["7-48", "7-49"])
            d = self.client.get(f"/api/reactions/{rid}").json()["comps"]
            self.assertEqual(len(d), 3)
            react = [c for c in d if c["role"] == "反应物"]
            self.assertEqual(len(react), 2)
            self.assertEqual([c["ref_code"] for c in react], ["7-48", "7-49"])
            self.assertTrue(all(c["label_is_smiles"] and c["mw"] for c in react))
            # 再次同步应保持幂等
            again = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                     json={"smiles": rxn})
            self.assertEqual(again.json()["added"], 0)
            self.assertEqual(again.json()["removed"], 0)
            self.assertEqual(len(self.client.get(f"/api/reactions/{rid}").json()["comps"]), 3)
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_plain_manual_mismatch_count_does_not_guess(self):
        """手填行数与反应式结构数不一致时不猜测，返回提示让用户补摩尔质量。"""
        rxn = "CCOC(=O)c1ccccc1.CCO>>NC(=O)c1ccccc1"
        r = self.client.post("/api/reactions", json={"title": "__scheme_plain_mismatch__"})
        rid = r.json()["id"]
        try:
            self.client.post(f"/api/reactions/{rid}/components",
                             json={"role": "反应物", "label": "7-48"})
            res = self.client.post(f"/api/reactions/{rid}/components/from-scheme",
                                   json={"smiles": rxn})
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["matched_by_order"], [])
            self.assertTrue(any("摩尔质量" in w for w in body.get("warnings", [])))
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_detail_marks_smiles_labels_and_not_plain_names(self):
        r = self.client.post("/api/reactions", json={"title": "__scheme_flag_test__"})
        rid = r.json()["id"]
        try:
            self.client.post(f"/api/reactions/{rid}/components", json={"role": "反应物", "label": "7-61"})
            self.client.post(f"/api/reactions/{rid}/components", json={"role": "产物", "label": "CCOC(=O)c1ccccc1"})
            d = self.client.get(f"/api/reactions/{rid}").json()
            by_label = {c["label"]: c["label_is_smiles"] for c in d["comps"]}
            self.assertFalse(by_label["7-61"])
            self.assertTrue(by_label["CCOC(=O)c1ccccc1"])
        finally:
            self.client.delete(f"/api/reactions/{rid}")


if __name__ == "__main__":
    unittest.main()
