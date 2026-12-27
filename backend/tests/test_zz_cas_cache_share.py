# -*- coding: utf-8 -*-
"""回归：23_ELN2 与 JSME2Excel 的 CAS 缓存双向共享（隔离临时目录）。"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vendor" / "elncore"))
import caslookup  # noqa: E402


class CasCacheShareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="eln2-cache-share-"))
        self.json_path = self.tmp / "cas_cache.json"
        self.sqlite_path = self.tmp / "cas_cache.sqlite"
        self.json_path.write_text(json.dumps({
            "50-00-0": {"smiles": "C=O", "source": "CAS Common Chemistry", "ts": "2026-12-24"},
        }), encoding="utf-8")
        con = sqlite3.connect(self.sqlite_path)
        con.execute("CREATE TABLE cas_cache(cas TEXT PRIMARY KEY, smiles TEXT, name TEXT, "
                    "cid TEXT, source TEXT, ts TEXT)")
        con.executemany("INSERT INTO cas_cache VALUES(?,?,?,?,?,?)", [
            ("64-17-5", "CCO", "Ethanol", "702", "cache", "2026-12-15"),
            ("50-00-0", "C=O", "Formaldehyde", "712", "cache", "2026-12-15"),
        ])
        con.commit()
        con.close()
        self.patches = [
            mock.patch.object(caslookup, "_cache_path", return_value=str(self.json_path)),
            mock.patch.object(caslookup, "_SHARED_SQLITE", str(self.sqlite_path)),
        ]
        for p in self.patches:
            p.start()
        caslookup._cache = caslookup._cache_mtime = caslookup._shared_mtime = None

    def tearDown(self):
        for p in self.patches:
            p.stop()
        caslookup._cache = caslookup._cache_mtime = caslookup._shared_mtime = None
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_load_merges_sqlite_without_overwriting_json(self):
        d = caslookup._load()
        self.assertEqual(d["50-00-0"]["source"], "CAS Common Chemistry")
        self.assertEqual(d["64-17-5"]["smiles"], "CCO")

    def test_remember_syncs_to_both(self):
        caslookup.remember("7732-18-5", "O", "CAS Common Chemistry")
        j = json.loads(self.json_path.read_text(encoding="utf-8"))
        self.assertEqual(j["7732-18-5"]["smiles"], "O")
        con = sqlite3.connect(self.sqlite_path)
        row = con.execute("SELECT smiles, source FROM cas_cache WHERE cas='7732-18-5'").fetchone()
        con.close()
        self.assertEqual(row, ("O", "CAS Common Chemistry"))

    def test_external_sqlite_insert_refreshes_cache(self):
        caslookup._load()                       # 先建立缓存
        con = sqlite3.connect(self.sqlite_path)
        con.execute("INSERT INTO cas_cache VALUES('67-56-1','CO','Methanol','709','cache','now')")
        con.commit()
        con.close()
        os.utime(self.sqlite_path, None)        # 确保 mtime 变化
        self.assertEqual(caslookup._load()["67-56-1"]["smiles"], "CO")


if __name__ == "__main__":
    unittest.main()
