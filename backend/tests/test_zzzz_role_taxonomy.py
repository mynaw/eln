# -*- coding: utf-8 -*-
"""反应组分角色分类（单值主角色）+ 功能标签（多选）回归。"""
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
    TMP = Path(tempfile.mkdtemp(prefix="eln2-roles-"))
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
rx = src_import("recexport")
pk = src_import("packexport")
stoich = src_import("stoich")
Store = src_import("store").Store


class RoleTaxonomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_vocabularies_disjoint_and_backward_compatible(self):
        self.assertFalse(set(rr.SAMPLE_MAIN_CATEGORIES) & set(rr.FUNCTION_TAGS))
        self.assertFalse(set(rr.INPUT_ROLES) & set(rr.OUTPUT_ROLES))
        # 旧角色全部仍有效，旧数据库无需迁移
        for old in ("反应物", "试剂", "催化剂", "溶剂", "产物", "收率"):
            self.assertIn(old, rr.ALL_ROLES)
        for need in ("起始物料", "后处理", "内标", "中间体", "副产物"):
            self.assertIn(need, rr.COMPONENT_ROLES)
        self.assertEqual(rr.role_sort_rank("收率"), 2)
        self.assertEqual(rr.role_sort_rank("副产物"), 1)
        self.assertEqual(rr.role_sort_rank("起始物料"), 0)
        self.assertEqual(rr.split_tags("基础有机试剂,碱,干燥剂"),
                         ["基础有机试剂", "碱", "干燥剂"])
        # 含斜杠的新标签不能被 / 拆开
        self.assertEqual(src_import("store_schema").parse_roles("高纯/专用试剂"),
                         ["高纯/专用试剂"])

    def test_component_functions_and_new_roles_via_api(self):
        r = self.client.post("/api/reactions", json={"title": "__roles_taxonomy__"})
        rid = r.json()["id"]
        try:
            body = {"role": "起始物料", "label": "底物", "mw": 200.0,
                    "amount": 1.0, "unit": "g", "equivalents": 1.0,
                    "functions": ["起始物料/构建单元", "碱"]}
            a = self.client.post(f"/api/reactions/{rid}/components", json=body)
            self.assertEqual(a.status_code, 200, a.text)
            cid = a.json()["id"]
            b = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "后处理", "label": "饱和食盐水",
                "functions": ["淬灭剂"],
            })
            self.assertEqual(b.status_code, 200, b.text)
            c = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "副产物", "label": "NaCl", "mw": 58.44,
            })
            self.assertEqual(c.status_code, 200, c.text)
            d = self.client.get(f"/api/reactions/{rid}").json()
            by_id = {x["id"]: x for x in d["comps"]}
            self.assertEqual(by_id[cid]["function_tags"], ["起始物料/构建单元", "碱"])
            self.assertEqual(by_id[b.json()["id"]]["function_tags"], ["淬灭剂"])
            # 输出角色排底部
            self.assertEqual([x["role"] for x in d["comps"]][-1], "副产物")
            # 非法角色拒绝
            bad = self.client.post(f"/api/reactions/{rid}/components",
                                   json={"role": "未知角色"})
            self.assertEqual(bad.status_code, 400)
            # PATCH 功能标签可清空
            p = self.client.patch(f"/api/components/{cid}", json={"functions": []})
            self.assertEqual(p.status_code, 200, p.text)
            d2 = self.client.get(f"/api/reactions/{rid}").json()
            self.assertEqual(next(x for x in d2["comps"] if x["id"] == cid)["function_tags"], [])
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_stoich_ignores_non_stoich_roles_and_accepts_starting_material(self):
        rows = [
            {"id": 1, "role": "起始物料", "label": "底物", "amount": 2.0,
             "unit": "g", "equivalents": 1.0, "mw": 200.0},
            {"id": 2, "role": "试剂", "label": "碱", "amount": 4.0,
             "unit": "g", "equivalents": 2.0, "mw": 100.0},
            {"id": 3, "role": "后处理", "label": "水", "amount": 50.0,
             "unit": "g", "equivalents": None, "mw": 18.0},
            {"id": 4, "role": "内标", "label": "内标", "amount": 0.05,
             "unit": "g", "equivalents": None, "mw": 250.0},
            {"id": 5, "role": "产物", "label": "产物", "mw": 400.0, "equivalents": 1.0},
        ]
        self.assertIsNone(stoich.eff_eq(rows[2]))
        self.assertIsNone(stoich.eff_eq(rows[3]))
        self.assertEqual(stoich.limiting_row(rows)["id"], 1)
        rep = stoich.yield_report(rows)
        self.assertEqual(rep["base"]["id"], 1)
        self.assertAlmostEqual(rep["items"][0]["theo_g"], 4.0, places=3)

    def test_exports_include_function_tags(self):
        td = Path(tempfile.mkdtemp(prefix="eln2-roles-exp-"))
        try:
            st = Store(path=str(td / "t.db"), attach_dir=str(td / "att"))
            rid = st.add_reaction(title="导出功能标签")
            st.add_component(rid, role="试剂", label="吡啶", mw=79.102,
                             amount=260, unit="mg", equivalents=11.0,
                             functions="碱,溶剂")
            st.add_component(rid, role="产物", label="产物X", mw=400.0)
            page = rx.gather(st, "reaction", rid)
            self.assertIn("吡啶（碱、溶剂）", page["comps"]["rows"][0][1])
            pkg = pk.gather(st, "reaction", rid)
            self.assertIn("吡啶（碱、溶剂）", pkg["comps"][0][1])
            self.assertIn("吡啶（碱、溶剂）", pkg["files"]["composition.csv"])
            st.conn.close()
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_signature_hash_unaffected_by_functions_column(self):
        td = Path(tempfile.mkdtemp(prefix="eln2-roles-sign-"))
        try:
            st = Store(path=str(td / "t.db"), attach_dir=str(td / "att"))
            rid = st.add_reaction(title="签名稳定性")
            st.add_component(rid, role="反应物", label="底物")
            con = sqlite3.connect(str(td / "t.db"))
            con.row_factory = sqlite3.Row
            h0 = sign_api._content_hash(con, "reaction", rid)
            h0_legacy = sign_api._content_hash(con, "reaction", rid, legacy_metadata=True)
            con.execute("UPDATE reaction_components SET functions='碱,溶剂' WHERE reaction_id=?",
                        (rid,))
            con.commit()
            h1 = sign_api._content_hash(con, "reaction", rid)
            h1_legacy = sign_api._content_hash(con, "reaction", rid, legacy_metadata=True)
            con.close()
            # 旧签名（v1）仍不因 functions 变红；新签名（v2）覆盖功能标签
            self.assertEqual(h0_legacy, h1_legacy)
            self.assertNotEqual(h0, h1)
            st.conn.close()
        finally:
            shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
