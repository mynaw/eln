# -*- coding: utf-8 -*-
"""2026-12-27 审查修复回归（lead 负责项）：
H1 批量 PDF 全库、H4 签名不与正文重叠、M1/M2 药剂排序、M5 标签检索、
M6 样品签名哈希、L5 非有限浮点。
沿用 test_security 建立的临时 ELN_DATA/ELN_DB；每条测试自己清理新增数据。
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-review-lead-"))
    from _eln_tmp import track_temp as _track_temp
    _track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import library_import, sample_sort, sign_api  # noqa: E402
from app.features_api import YieldIn  # noqa: E402
from app.main import app  # noqa: E402
from app.service import open_store, src_import  # noqa: E402
from app.write_samples import SampleIn  # noqa: E402
from pydantic import ValidationError  # noqa: E402


def _sample_names(names):
    return [x["name"] for x in sample_sort.sort_samples([{"name": n} for n in names])]


class BatchPdfAllFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_default_all_reaction_and_sample_succeed(self):
        s = self.client.post("/api/samples", json={"name": "__batch_sample__", "smiles": "CCO"})
        self.assertEqual(s.status_code, 200, s.text)
        sid = s.json()["id"]
        r = self.client.post("/api/reactions", json={"title": "__batch_reaction__"})
        self.assertEqual(r.status_code, 200, r.text)
        rid = r.json()["id"]
        try:
            for kind in ("reaction", "sample"):
                res = self.client.post("/api/batchpdf", json={"kind": kind, "title": "__batch_all__"})
                self.assertEqual(res.status_code, 200, f"{kind}: {res.text[:500]}")
                self.assertGreaterEqual(res.json().get("count", 0), 1)
        finally:
            self.client.delete(f"/api/samples/{sid}")
            self.client.delete(f"/api/reactions/{rid}")


class SignatureOverlapFixes(unittest.TestCase):
    def test_long_body_does_not_overlap_signature_or_date(self):
        import pymupdf
        rx = src_import("recexport")
        body = "\n".join(
            ["This is a long reaction procedure line that describes addition of reagent, "
             "stirring, monitoring, quenching and extraction in detail. " * 4] * 40
        )
        page = {
            "title": "__signature_overlap__", "kind": "反应",
            "created": "2026-11-11T18:45+08:00", "exported_at": "2026-12-27T18:00+08:00",
            "fields": [], "image_png": b"", "image_svg": "", "image_caption": "",
            "comps": None, "summary": "", "procedure": body, "blocks": [], "note": "",
            "attachments": [], "att_paths": [],
        }
        with tempfile.TemporaryDirectory(prefix="eln2-sig-") as td:
            path = Path(td) / "sig.pdf"
            rx.build_pdf(page, str(path))
            doc = pymupdf.open(path)
            try:
                self.assertGreaterEqual(len(doc), 3)
                for page_no, pg in enumerate(doc, 1):
                    imgs = pg.get_images(full=True)
                    self.assertEqual(len(imgs), 1, f"page {page_no} 缺签名图")
                    sig = pymupdf.Rect(pg.get_image_rects(imgs[0][0])[0])
                    footer, body_spans = [], []
                    for block in pg.get_text("dict")["blocks"]:
                        for line in block.get("lines", []):
                            for span in line["spans"]:
                                text = (span.get("text") or "").strip()
                                if not text:
                                    continue
                                r = pymupdf.Rect(span["bbox"])
                                if "实验人" in text or "实验日期" in text or text == "2026-11-11":
                                    footer.append(r)
                                else:
                                    body_spans.append((text, r))
                    self.assertTrue(body_spans)
                    for text, r in body_spans:
                        self.assertFalse(r.intersects(sig),
                                         f"page {page_no}: 正文 {text[:30]!r} 压到签名图")
                        for fr in footer:
                            self.assertFalse(r.intersects(fr),
                                             f"page {page_no}: 正文 {text[:30]!r} 压到签名/日期文字")
            finally:
                doc.close()


class SampleSortFixes(unittest.TestCase):
    def test_natural_order_inside_chinese_names(self):
        cases = [
            (["尿嘧啶10", "尿嘧啶2"], ["尿嘧啶2", "尿嘧啶10"]),
            (["维生素B10", "维生素B2"], ["维生素B2", "维生素B10"]),
            (["2-氯", "10-氯"], ["2-氯", "10-氯"]),
        ]
        old = sample_sort._lazy_pinyin
        try:
            for names, want in cases:
                got = _sample_names(names)
                self.assertEqual(got, want, f"pypinyin {names}")
            if old is not None:
                sample_sort._lazy_pinyin = None
                try:
                    for names, want in cases:
                        self.assertEqual(_sample_names(names), want, f"native {names}")
                finally:
                    sample_sort._lazy_pinyin = old
        finally:
            sample_sort._lazy_pinyin = old

    def test_blank_and_symbol_names_do_not_crash(self):
        old = sample_sort._lazy_pinyin
        try:
            for mode in ("pypinyin", "native"):
                sample_sort._lazy_pinyin = old if mode == "pypinyin" else None
                got = _sample_names(["~x", "", "!", "[(2R)-x]"])
                self.assertEqual(got[0], "")
                self.assertEqual(sorted(got), sorted(["", "~x", "!", "[(2R)-x]"]))
        finally:
            sample_sort._lazy_pinyin = old


class SearchTagFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_substructure_search_honours_tags(self):
        ids = []
        try:
            for tag in ("__tagA__", "__tagB__"):
                r = self.client.post("/api/samples", json={"name": f"__search_{tag}__", "smiles": "CCO"})
                self.assertEqual(r.status_code, 200, r.text)
                sid = r.json()["id"]
                ids.append(sid)
                p = self.client.patch(f"/api/samples/{sid}", json={
                    "tags": [{"name": tag, "color": "#3b82f6"}]})
                self.assertEqual(p.status_code, 200, p.text)
            base = self.client.get("/api/search", params={"q": "CCO", "mode": "sub", "limit": 500})
            self.assertEqual(base.status_code, 200, base.text)
            base_ids = {x["id"] for x in base.json()["items"]}
            self.assertTrue(set(ids) <= base_ids, "子结构检索应命中两条 CCO")
            res = self.client.get("/api/search", params={
                "q": "CCO", "mode": "sub", "limit": 500, "tags": "__tagA__"})
            self.assertEqual(res.status_code, 200, res.text)
            hit_ids = {x["id"] for x in res.json()["items"]}
            self.assertEqual(hit_ids, {ids[0]})
            res2 = self.client.get("/api/search", params={
                "q": "CCO", "mode": "sub", "limit": 500, "tags": "__tagB__"})
            self.assertEqual({x["id"] for x in res2.json()["items"]}, {ids[1]})
            # 多标签 OR 语义
            res3 = self.client.get("/api/search", params=[
                ("q", "CCO"), ("mode", "sub"), ("limit", "500"),
                ("tags", "__tagA__"), ("tags", "__tagB__")])
            self.assertEqual({x["id"] for x in res3.json()["items"]}, set(ids))
        finally:
            for sid in ids:
                self.client.delete(f"/api/samples/{sid}")


class SignHashFixes(unittest.TestCase):
    def test_sample_hash_ignores_same_id_reaction_components(self):
        sid, rid = 990871, 990871
        with open_store() as (st, _):
            st.conn.execute("DELETE FROM reaction_components WHERE reaction_id=?", (rid,))
            st.conn.execute("DELETE FROM samples WHERE id=?", (sid,))
            st.conn.execute("DELETE FROM reactions WHERE id=?", (rid,))
            st.conn.execute("INSERT INTO samples(id,name) VALUES (?,?)", (sid, "__hash_sample__"))
            st.conn.execute("INSERT INTO reactions(id,title) VALUES (?,?)", (rid, "__hash_reaction__"))
            st.conn.commit()
            before = sign_api._content_hash(st.conn, "sample", sid)
            st.conn.execute(
                "INSERT INTO reaction_components(reaction_id, role, amount) VALUES (?,?,?)",
                (rid, "反应物", 1.0))
            st.conn.commit()
            after = sign_api._content_hash(st.conn, "sample", sid)
            self.assertEqual(before, after, "修改同 id 反应组分不应改变样品签名哈希")
            legacy_before = sign_api._content_hash(st.conn, "sample", sid, legacy_comps=True)
            st.conn.execute("UPDATE reaction_components SET amount=? WHERE reaction_id=?", (2.0, rid))
            st.conn.commit()
            legacy_after = sign_api._content_hash(st.conn, "sample", sid, legacy_comps=True)
            self.assertNotEqual(legacy_before, legacy_after, "legacy_comps 兼容分支应复现旧格式")
            # 反应自身的哈希仍应包含组分
            rb = sign_api._content_hash(st.conn, "reaction", rid)
            st.conn.execute("UPDATE reaction_components SET amount=? WHERE reaction_id=?", (3.0, rid))
            st.conn.commit()
            self.assertNotEqual(rb, sign_api._content_hash(st.conn, "reaction", rid))
            st.conn.execute("DELETE FROM reaction_components WHERE reaction_id=?", (rid,))
            st.conn.execute("DELETE FROM samples WHERE id=?", (sid,))
            st.conn.execute("DELETE FROM reactions WHERE id=?", (rid,))
            st.conn.commit()


class CookieSecureFixes(unittest.TestCase):
    def test_https_cookie_flag_works_behind_proxy_without_trusting_peer(self):
        from types import SimpleNamespace
        from app.auth_api import _secure_cookie
        from starlette.datastructures import Headers

        def make(scheme, headers=None):
            return SimpleNamespace(
                url=SimpleNamespace(scheme=scheme),
                headers=Headers(headers or {}),
            )

        self.assertTrue(_secure_cookie(make("https")))
        self.assertTrue(_secure_cookie(make("http", {"x-forwarded-proto": "https"})))
        self.assertFalse(_secure_cookie(make("http")))
        self.assertFalse(_secure_cookie(make("http", {"x-forwarded-proto": "http"})))


class FiniteNumberFixes(unittest.TestCase):
    def test_import_rejects_non_finite_numbers(self):
        self.assertIsNone(library_import._parse_number("inf"))
        self.assertIsNone(library_import._parse_number("-Infinity"))
        self.assertIsNone(library_import._parse_number("nan"))
        self.assertIsNone(library_import._parse_number("1e999"))
        row = library_import.map_row({"名称": "__finite__", "分子量": "inf",
                                      "用量": "nan"}, 1)
        self.assertNotIn("mw", row)
        self.assertNotIn("amount", row)
        # 合法规格仍正常拆成 amount+unit
        row2 = library_import.map_row({"名称": "__finite2__", "分子量": "inf",
                                       "规格": "5g"}, 2)
        self.assertEqual(row2.get("amount"), 5.0)
        self.assertEqual(row2.get("unit"), "g")

    def test_pydantic_rejects_non_finite_floats(self):
        with self.assertRaises(ValidationError):
            SampleIn(name="x", amount=float("inf"))
        with self.assertRaises(ValidationError):
            YieldIn(mass_g=float("inf"))
        with self.assertRaises(ValidationError):
            YieldIn(mass_g=1.0, product_mw=float("nan"))


if __name__ == "__main__":
    unittest.main()
