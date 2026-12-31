# -*- coding: utf-8 -*-
"""结构检索（子结构 / 相似度 / 精确 / InChIKey）回归测试。"""
import os
import shutil
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vendor" / "elncore"))
import structure_search as ss  # noqa: E402

URACIL = "O=c1cc[nH]c(=O)[nH]1"
URACIL_IK = "ISAKRJDGNUQOIC-UHFFFAOYSA-N"


class TestStructureSearch(unittest.TestCase):
    def setUp(self):
        self.db = Path(os.environ.get("ELN_DB", ":memory:"))
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE samples (id INTEGER PRIMARY KEY, name TEXT, code TEXT,
                smiles TEXT, molfile TEXT, inchikey TEXT, formula TEXT, mw REAL);
            CREATE TABLE drawings (id INTEGER PRIMARY KEY, owner_type TEXT, owner_id INTEGER,
                title TEXT, smiles TEXT);
            CREATE TABLE reactions (id INTEGER PRIMARY KEY, title TEXT, code TEXT);
        """)
        self.conn.execute(
            "INSERT INTO samples VALUES (1,'尿嘧啶','7-1',?,NULL,?,'C4H4N2O2',112.09)",
            (URACIL, URACIL_IK))
        self.conn.execute(
            "INSERT INTO samples VALUES (2,'乙醇','7-2','CCO',NULL,"
            "'LFQSCWFLJHTTHZ-UHFFFAOYSA-N','C2H6O',46.07)")
        self.conn.execute("INSERT INTO reactions VALUES (3,'尿嘧啶偶联','R-3')")
        self.conn.execute(
            "INSERT INTO drawings VALUES (10,'reaction',3,'反应式',?)",
            (f"{URACIL}.CCO>>CC(=O)O",))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_inchikey_exact_and_prefix(self):
        for q in (URACIL_IK, "ISAKRJDGNUQOIC"):
            hits = ss.search(self.conn, q, mode="inchikey")
            self.assertEqual([(h["kind"], h["id"]) for h in hits], [("sample", 1)])

    def test_substructure_hits_sample_and_reaction(self):
        hits = ss.search(self.conn, URACIL, mode="substructure")
        keys = {(h["kind"], h["id"]) for h in hits}
        self.assertIn(("sample", 1), keys)
        self.assertIn(("reaction", 3), keys)
        self.assertNotIn(("sample", 2), keys)
        rx = next(h for h in hits if h["kind"] == "reaction")
        self.assertEqual(rx["name"], "尿嘧啶偶联")

    def test_similarity_and_exact(self):
        sim = ss.search(self.conn, URACIL, mode="similarity", threshold=0.9)
        self.assertIn(("sample", 1), {(h["kind"], h["id"]) for h in sim})
        exact = ss.search(self.conn, URACIL, mode="exact")
        self.assertIn(("sample", 1), {(h["kind"], h["id"]) for h in exact})
        self.assertNotIn(("sample", 2), {(h["kind"], h["id"]) for h in exact})

    def test_invalid_query(self):
        with self.assertRaises(ValueError):
            ss.search(self.conn, "not-a-smiles!!!", mode="substructure")
        with self.assertRaises(ValueError):
            ss.search(self.conn, URACIL, mode="inchikey")
        with self.assertRaises(ValueError):
            ss.search(self.conn, URACIL, mode="unknown")


if __name__ == "__main__":
    unittest.main()
