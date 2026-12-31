# -*- coding: utf-8 -*-
"""药剂统一排序回归：首数字 → 字母 → 中文拼音首字母，同类内自然序。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-sort-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import sample_sort  # noqa: E402
from app.main import app  # noqa: E402
from app.service import open_store  # noqa: E402

NAMES = ["尿嘧啶", "DBU", "2F-uridine", "DMAP", "核糖",
         "10-碘", "腺苷", "a-试剂", "阿糖胞苷", "王强", "1-甲基", "Boc2O"]
EXPECTED = ["1-甲基", "2F-uridine", "10-碘", "a-试剂", "Boc2O",
            "DBU", "DMAP", "阿糖胞苷", "核糖", "尿嘧啶", "王强", "腺苷"]


class SampleSortTests(unittest.TestCase):
    def test_rule_order(self):
        got = [x["name"] for x in sample_sort.sort_samples(
            [{"name": n} for n in NAMES])]
        self.assertEqual(got, EXPECTED)

    def test_fallback_without_pypinyin(self):
        old = sample_sort._lazy_pinyin
        sample_sort._lazy_pinyin = None
        try:
            got = [x["name"] for x in sample_sort.sort_samples(
                [{"name": n} for n in NAMES])]
            self.assertEqual(got, EXPECTED)
        finally:
            sample_sort._lazy_pinyin = old

    def test_api_samples_sorted(self):
        client = TestClient(app)
        with open_store() as (st, _):
            ids = []
            for n in ("尿嘧啶", "DBU", "1-甲基", "阿糖胞苷"):
                ids.append(st.conn.execute(
                    "INSERT INTO samples(name) VALUES (?)", (n,)).lastrowid)
            st.conn.commit()
        try:
            r = client.get("/api/samples")
            self.assertEqual(r.status_code, 200)
            names = [x["name"] for x in r.json() if x["name"] in ("尿嘧啶", "DBU", "1-甲基", "阿糖胞苷")]
            self.assertEqual(names, ["1-甲基", "DBU", "阿糖胞苷", "尿嘧啶"])
        finally:
            with open_store() as (st, _):
                for sid in ids:
                    st.conn.execute("DELETE FROM samples WHERE id=?", (sid,))
                st.conn.commit()


if __name__ == "__main__":
    unittest.main()
