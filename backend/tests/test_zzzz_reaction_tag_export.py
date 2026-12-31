# -*- coding: utf-8 -*-
"""反应标签随导出保留 + 列表多选导出（合并 PDF / 所选反应 .eln）回归。"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("ELN_DB"):
    TMP = Path(tempfile.mkdtemp(prefix="eln2-tag-export-"))
    from _eln_tmp import track_temp
    track_temp(TMP)
    os.environ["ELN_DATA"] = str(TMP / "data")
    os.environ["ELN_DB"] = str(TMP / "data" / "eln.db")
    os.environ["ELN_AUTH"] = "0"
    if str(ROOT / "backend") not in sys.path:
        sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from app import service  # noqa: E402
from app.main import app  # noqa: E402
from app.service import open_store  # noqa: E402

recexport = service.src_import("recexport")
packexport = service.src_import("packexport")
store_tags = service.src_import("store_tags")


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _pdf_text(data_or_path) -> str:
    import pymupdf
    if isinstance(data_or_path, (bytes, bytearray)):
        doc = pymupdf.open(stream=bytes(data_or_path), filetype="pdf")
    else:
        doc = pymupdf.open(str(data_or_path))
    try:
        return "\n".join(page.get_text() for page in doc)
    finally:
        doc.close()


class TagParsingTests(unittest.TestCase):
    def test_tag_names_handles_json_plain_and_bad_data(self):
        self.assertEqual(store_tags.tag_names(None), [])
        self.assertEqual(store_tags.tag_names(""), [])
        self.assertEqual(store_tags.tag_names("[broken"), [])
        self.assertEqual(store_tags.tag_names("not-json"), ["not-json"])
        self.assertEqual(
            store_tags.tag_names(json.dumps([
                {"name": "成功", "color": "#22c55e"},
                {"name": " 反应不完全 "},
                {"name": "成功"},
                "失败",
                {"name": ""},
            ], ensure_ascii=False)),
            ["成功", "反应不完全", "失败"])
        self.assertEqual(store_tags.tag_text("成功，失败"), "成功、失败")


class ReactionTagExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def _tagged(self, title: str, names: list[str]) -> int:
        r = self.client.post("/api/reactions", json={
            "title": title,
        })
        self.assertEqual(r.status_code, 200, r.text)
        rid = r.json()["id"]
        r = self.client.patch(f"/api/reactions/{rid}", json={
            "tags": [{"name": n, "color": "#22c55e"} for n in names],
        })
        self.assertEqual(r.status_code, 200, r.text)
        return rid

    def _sample(self, name: str, names: list[str] | None = None) -> int:
        body = {"name": name, "smiles": "CCO"}
        r = self.client.post("/api/samples", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]
        if names:
            r = self.client.patch(f"/api/samples/{sid}", json={
                "tags": [{"name": n, "color": "#22c55e"} for n in names],
            })
            self.assertEqual(r.status_code, 200, r.text)
        return sid

    def test_single_record_tag_in_gather_md_pdf_docx_and_print(self):
        rid = self._tagged("__tag单条__", ["成功", "反应不完全"])
        try:
            with open_store() as (st, _):
                page = recexport.gather(st, "reaction", rid, att_paths=True)
            fields = dict(page["fields"])
            self.assertEqual(fields.get("标签"), "成功、反应不完全")

            r = self.client.get(f"/api/export/record/reaction/{rid}?fmt=md")
            self.assertEqual(r.status_code, 200, r.text[:200])
            md = r.text
            self.assertIn("tags: 成功、反应不完全", md)
            self.assertIn("| tags | 成功、反应不完全 |", md)

            r = self.client.get(f"/api/export/record/reaction/{rid}?fmt=pdf")
            self.assertEqual(r.status_code, 200, r.text[:200] if r.status_code != 200 else "")
            txt = _compact(_pdf_text(r.content))
            self.assertIn("标签", txt)
            self.assertIn("成功、反应不完全", txt)

            r = self.client.get(f"/api/export/record/reaction/{rid}?fmt=docx")
            self.assertEqual(r.status_code, 200)
            from docx import Document
            doc = Document(io.BytesIO(r.content))
            bits = [p.text for p in doc.paragraphs]
            for tbl in doc.tables:
                for row in tbl.rows:
                    bits.extend(c.text for c in row.cells)
            self.assertIn("成功、反应不完全", "\n".join(bits))

            r = self.client.get(f"/print/reaction/{rid}")
            self.assertEqual(r.status_code, 200)
            self.assertIn("成功、反应不完全", r.text)
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_single_eln_and_markdown_include_tags(self):
        rid = self._tagged("__tagELN__", ["成功", "失败"])
        try:
            r = self.client.get("/api/export/eln",
                                params={"kind": "reaction", "oid": rid})
            self.assertEqual(r.status_code, 200, r.text[:200])
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                rec_files = [n for n in zf.namelist() if n.endswith("/record.json")]
                self.assertEqual(len(rec_files), 1, zf.namelist())
                meta = json.loads(zf.read(rec_files[0]).decode("utf-8"))["meta"]
                self.assertEqual(meta["tags"], "成功、失败")
                md = zf.read(rec_files[0][:-len("record.json")] + "record.md").decode("utf-8")
                self.assertIn("tags: 成功、失败", md)
                crate = json.loads(zf.read(
                    next(n for n in zf.namelist()
                         if n.endswith("/ro-crate-metadata.json"))).decode("utf-8"))
                ent = next(e for e in crate["@graph"] if e.get("identifier") == f"reaction:{rid}")
                self.assertEqual(ent.get("keywords"), "成功、失败")
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_untagged_record_has_no_empty_tags_field(self):
        r = self.client.post("/api/reactions", json={"title": "__tag无标签__"})
        self.assertEqual(r.status_code, 200, r.text)
        rid = r.json()["id"]
        try:
            with open_store() as (st, _):
                pkg = packexport.gather(st, "reaction", rid)
            self.assertNotIn("tags", pkg["meta"])
            md = packexport.record_markdown(pkg)
            self.assertNotIn("tags:", md)
            self.assertNotIn("| tags |", md)
        finally:
            self.client.delete(f"/api/reactions/{rid}")

    def test_isa_animl_and_sample_tags_are_included(self):
        rid = self._tagged("__tag标准__", ["成功"])
        sid = self._sample("__tag药剂__", ["成功"])
        try:
            r = self.client.post(f"/api/reactions/{rid}/components", json={
                "role": "试剂", "label": "DCM", "amount": 1.0, "unit": "mL"})
            self.assertEqual(r.status_code, 200, r.text)
            r = self.client.post("/api/export/save", json={"fmt": "isa", "kind": "reaction", "oid": rid})
            self.assertEqual(r.status_code, 200, r.text)
            path = Path(r.json()["path"])
            try:
                import csv
                with zipfile.ZipFile(path) as zf:
                    assay = next(n for n in zf.namelist() if n.startswith("a_"))
                    rows = list(csv.reader(io.StringIO(zf.read(assay).decode("utf-8")),
                                           delimiter="\t"))
                head = rows[0]
                self.assertIn("Parameter Value[Tags]", head)
                self.assertEqual(rows[1][head.index("Parameter Value[Tags]")], "成功")
                for row in rows:
                    self.assertEqual(len(row), len(head))
            finally:
                path.unlink(missing_ok=True)

            r = self.client.post("/api/export/save", json={"fmt": "animl", "kind": "reaction", "oid": rid})
            self.assertEqual(r.status_code, 200, r.text)
            path = Path(r.json()["path"])
            try:
                import xml.etree.ElementTree as ET
                root = ET.parse(path).getroot()
                ns = {"a": "urn:org:astm:animl:schema:core:draft:0.90"}
                p = root.find(".//a:Parameter[@name='Tags']/a:S", ns)
                self.assertEqual(p.text if p is not None else None, "成功")
            finally:
                path.unlink(missing_ok=True)

            # 药剂标签同样带出（PDF 与 print）
            r = self.client.get(f"/api/export/record/sample/{sid}?fmt=pdf")
            self.assertEqual(r.status_code, 200)
            self.assertIn("成功", _compact(_pdf_text(r.content)))
        finally:
            self.client.delete(f"/api/reactions/{rid}")
            self.client.delete(f"/api/samples/{sid}")

    def test_batch_pdf_selected_ids_includes_tags_and_excludes_others(self):
        a = self._tagged("__tag批量A__", ["成功", "反应不完全"])
        b = self._tagged("__tag批量B__", ["失败"])
        c = self._tagged("__tag批量C__", ["成功"])
        out = None
        try:
            r = self.client.post("/api/batchpdf", json={
                "kind": "reaction", "ids": [b, a], "title": "__多选导出回归__"})
            self.assertEqual(r.status_code, 200, r.text[:400])
            data = r.json()
            self.assertEqual(data["count"], 2)
            out = Path(data["path"])
            self.assertTrue(out.is_file())
            txt = _compact(_pdf_text(out))
            self.assertIn("__tag批量A__", txt)
            self.assertIn("__tag批量B__", txt)
            self.assertIn("成功、反应不完全", txt)
            self.assertIn("失败", txt)
            self.assertNotIn("__tag批量C__", txt)
        finally:
            if out:
                out.unlink(missing_ok=True)
            for x in (a, b, c):
                self.client.delete(f"/api/reactions/{x}")

    def test_eln_selected_ids_only_includes_chosen_and_linked_samples(self):
        s1 = self._sample("__tag关联药剂1__", ["成功"])
        s2 = self._sample("__tag未选药剂2__", ["失败"])
        a = self._tagged("__tag选A__", ["成功"])
        b = self._tagged("__tag选B__", ["失败"])
        c = self._tagged("__tag未选C__", ["反应不完全"])
        path = None
        try:
            # A/B 各关联一个药剂；C 关联 s2，但 C 未选，s2 不应被带出
            for rid, sid in ((a, s1), (b, s1), (c, s2)):
                r = self.client.post(f"/api/reactions/{rid}/components", json={
                    "role": "产物", "sample_id": sid, "amount": 1.0, "unit": "g"})
                self.assertEqual(r.status_code, 200, r.text)
            r = self.client.get("/api/export/eln", params={"ids": f"{b},{a}"})
            self.assertEqual(r.status_code, 200, r.text[:300])
            with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                names = zf.namelist()
                self.assertTrue(any(f"reaction-{a}-" in n and n.endswith("/record.md") for n in names),
                                names)
                self.assertTrue(any(f"reaction-{b}-" in n for n in names), names)
                self.assertFalse(any(f"reaction-{c}-" in n for n in names), names)
                self.assertTrue(any(f"sample-{s1}-" in n for n in names), names)
                self.assertFalse(any(f"sample-{s2}-" in n for n in names), names)
                rec = next(n for n in names if f"reaction-{a}-" in n and n.endswith("/record.json"))
                meta = json.loads(zf.read(rec).decode("utf-8"))["meta"]
                self.assertEqual(meta["tags"], "成功")

            r = self.client.post("/api/export/save", json={"fmt": "eln", "ids": [a, b]})
            self.assertEqual(r.status_code, 200, r.text[:300])
            path = Path(r.json()["path"])
            self.assertTrue(path.is_file())
            with zipfile.ZipFile(path) as zf:
                self.assertTrue(any(f"reaction-{a}-" in n for n in zf.namelist()))
                self.assertFalse(any(f"reaction-{c}-" in n for n in zf.namelist()))

            # 互斥/非法参数
            r = self.client.get("/api/export/eln", params={"ids": f"{a}", "collection": "1"})
            self.assertEqual(r.status_code, 400)
            r = self.client.get("/api/export/eln", params={"ids": "abc"})
            self.assertEqual(r.status_code, 400)
            r = self.client.get("/api/export/eln", params={"ids": "99999999"})
            self.assertEqual(r.status_code, 400)
            # 空 ids 不能退化成整库/全部导出
            r = self.client.post("/api/export/save", json={"fmt": "eln", "ids": []})
            self.assertEqual(r.status_code, 400)
            r = self.client.post("/api/batchpdf", json={
                "kind": "reaction", "ids": [], "title": "__空多选__"})
            self.assertEqual(r.status_code, 400)
        finally:
            if path:
                path.unlink(missing_ok=True)
            for x in (a, b, c):
                self.client.delete(f"/api/reactions/{x}")
            for x in (s1, s2):
                self.client.delete(f"/api/samples/{x}")


if __name__ == "__main__":
    unittest.main()
