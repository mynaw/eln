# -*- coding: utf-8 -*-
"""极性变化 / 诱导共轭 优化回归（2026-12-30）：
- 极性描述符和 SMARTS 计数缓存：返回副本、重复调用稳定
- 电子效应基团原子索引必须与绘图使用的 molfile 原子顺序一致（SMILES/molfiles 重排场景）
- 电子效应 SVG 缓存命中
"""
from __future__ import annotations

import os
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-polarity-opt-"))
    from _eln_tmp import track_temp
    track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from rdkit import Chem  # noqa: E402

from app import effects_api  # noqa: E402
from app.main import app  # noqa: E402
from app.service import src_import  # noqa: E402


class PolarityEffectsOptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.polarity = src_import("polarity")
        cls.effects = src_import("effects")
        cls.chem = src_import("chem")

    def test_polarity_cache_returns_copies_and_is_stable(self):
        p = self.polarity
        p._descriptors_cached.cache_clear()
        p._group_counts_cached.cache_clear()
        a = p.descriptors("CC(=O)Nc1ccc(O)cc1")
        self.assertEqual(a["formula"], "C8H9NO2")
        self.assertAlmostEqual(a["mw"], 151.16, places=1)
        # 调用方修改返回值不能污染缓存
        a["logp"] = 999
        b = p.descriptors("CC(=O)Nc1ccc(O)cc1")
        self.assertNotEqual(b["logp"], 999)
        self.assertEqual(b["formula"], "C8H9NO2")
        info = p._descriptors_cached.cache_info()
        self.assertGreaterEqual(info.hits, 1)
        # SMARTS 只编译一次，计数有缓存
        g1 = p.group_counts("O=C(O)c1ccccc1")
        g2 = p.group_counts("O=C(O)c1ccccc1")
        self.assertEqual(g1, g2)
        self.assertGreaterEqual(g1.get("羧酸", 0), 1)
        self.assertGreaterEqual(p._group_counts_cached.cache_info().hits, 1)
        self.assertEqual(p._compiled_groups.cache_info().misses, 1)
        # 完整 compare 连续两次结果一致，且可电离基团提示正常
        r1 = p.compare("CCO", "CC(=O)O")
        r2 = p.compare("CCO", "CC(=O)O")
        self.assertEqual(r1["verdict"], r2["verdict"])
        self.assertEqual(r1["delta"], r2["delta"])
        self.assertIsInstance(r1["groups"], list)
        self.assertIn("lines", r1)

    def test_effects_atoms_use_molfile_order(self):
        # 生成一个与 canonical SMILES 原子顺序不同、但化学等价的 molfile：
        # 模拟 Ketcher 画图/外部工具保存后的重排原子顺序。
        m = Chem.MolFromSmiles("CC(=O)Nc1ccc(O)cc1")
        idx = list(range(m.GetNumAtoms()))
        random.Random(3).shuffle(idx)
        renumbered = Chem.RenumberAtoms(m, idx)
        block = Chem.MolToMolBlock(renumbered)
        r = self.client.post("/api/samples", json={
            "name": "__effects_atom_order__", "smiles": block,
        })
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        try:
            conn = sqlite3.connect(os.environ["ELN_DB"])
            conn.row_factory = sqlite3.Row
            try:
                row = dict(conn.execute("SELECT * FROM samples WHERE id=?", (sid,)).fetchone())
            finally:
                conn.close()
            self.assertTrue(row["molfile"])
            mol_from_molfile = self.chem.mol_from_record(row)
            expected = [(h["rec"]["name"], sorted(int(a) for a in h["atoms"]))
                        for h in self.effects.scan_molecule(row["smiles"], mol=mol_from_molfile)]
            # 旧的 SMILES-only 扫描结果与 molfile 绘图顺序不同，证明用例能复现旧缺陷
            old = [(h["rec"]["name"], sorted(int(a) for a in h["atoms"]))
                   for h in self.effects.scan_molecule(row["smiles"])]
            self.assertNotEqual(expected, old)
            self.assertIn("乙酰氨基", [x[0] for x in expected])

            # 清掉缓存，强制新路径重新扫描
            effects_api._scan_groups_cached.cache_clear()
            info = self.client.get(f"/api/effects/sample/{sid}")
            self.assertEqual(info.status_code, 200, info.text)
            got = [(g["name"], g["atoms"]) for g in info.json()["groups"]]
            self.assertEqual(got, expected)
            # 第二次读取命中缓存，结果相等
            info2 = self.client.get(f"/api/effects/sample/{sid}").json()
            self.assertEqual([(g["name"], g["atoms"]) for g in info2["groups"]], got)
            self.assertGreaterEqual(effects_api._scan_groups_cached.cache_info().hits, 1)
        finally:
            self.client.delete(f"/api/samples/{sid}")

    def test_effects_svg_cache_hit(self):
        r = self.client.post("/api/samples", json={"name": "__effects_svg_cache__", "smiles": "CCO"})
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        try:
            with effects_api._SVG_CACHE_LOCK:
                effects_api._SVG_CACHE.clear()
            url = f"/api/effects/sample/{sid}/svg?mode=both&w=400&h=300"
            r1 = self.client.get(url)
            self.assertEqual(r1.status_code, 200, r1.text[:200])
            self.assertIn(b"<svg", r1.content[:200])
            r2 = self.client.get(url)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r1.content, r2.content)
            with effects_api._SVG_CACHE_LOCK:
                self.assertGreaterEqual(len(effects_api._SVG_CACHE), 1)
            # 不同 mode 必须生成不同缓存键/图
            r3 = self.client.get(f"/api/effects/sample/{sid}/svg?mode=conjugated&w=400&h=300")
            self.assertEqual(r3.status_code, 200)
            self.assertNotEqual(r1.content, r3.content)
        finally:
            self.client.delete(f"/api/samples/{sid}")


if __name__ == "__main__":
    unittest.main()
