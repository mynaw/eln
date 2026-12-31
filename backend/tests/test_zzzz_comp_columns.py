# -*- coding: utf-8 -*-
"""反应组成列顺序：角色 → 物质 → 用量 → 摩尔量 → 当量（界面与各导出统一）。"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from app.service import src_import

rx = src_import("recexport")
pk = src_import("packexport")
Store = src_import("store").Store


class CompColumnOrderTests(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp(prefix="eln2-compcol-"))
        self.st = Store(path=str(self.td / "t.db"), attach_dir=str(self.td / "att"))
        sid = self.st.add_sample(name="7-61", mw=606.698, code="7-61")
        self.rid = self.st.add_reaction(title="列顺序测试")
        self.st.add_component(self.rid, role="反应物", sample_id=sid,
                              amount=181.29, unit="mg", equivalents=1.0)
        self.st.add_component(self.rid, role="反应物", label="吡啶",
                              amount=260, unit="mg", equivalents=11.0, mw=79.102)
        self.st.add_component(self.rid, role="产物", label="7-62",
                              equivalents=1.0, mw=659.766)

    def tearDown(self):
        try:
            self.st.conn.close()
        finally:
            shutil.rmtree(self.td, ignore_errors=True)

    def test_pdf_docx_comps_head_and_row_order(self):
        page = rx.gather(self.st, "reaction", self.rid)
        self.assertEqual(page["comps"]["head"],
                         ["角色", "物质", "摩尔质量", "用量", "摩尔量", "当量"])
        row = page["comps"]["rows"][0]
        self.assertEqual(row, ["反应物", "7-61", "606.698", "181.29 mg", "0.30", "1"])
        row2 = page["comps"]["rows"][1]
        self.assertEqual(row2, ["反应物", "吡啶", "79.102", "260 mg", "3.29", "11"])
        # 产物无用量：用量/摩尔量留空，当量为 1；MW 沿用产物分子量
        self.assertEqual(page["comps"]["rows"][2],
                         ["产物", "7-62", "659.766", "", "—", "1"])
        # 实际 PDF 表头与数值顺序：角色 物质 摩尔质量 用量 摩尔量 当量
        import pymupdf
        out = self.td / "col.pdf"
        rx.build_pdf(page, str(out))
        d = pymupdf.open(out)
        try:
            txt = "\n".join(pg.get_text() for pg in d)
        finally:
            d.close()
        self.assertIn("606.698", txt)
        pos = [txt.index(h) for h in ("摩尔质量", "用量", "摩尔量", "当量")]
        self.assertEqual(pos, sorted(pos))

    def test_markdown_table_and_csv_order(self):
        pkg = pk.gather(self.st, "reaction", self.rid)
        self.assertEqual(pkg["comps"][0][:6],
                         ["反应物", "7-61", "606.698", "181.29 mg", "0.30", "1"])
        md = pk.record_markdown(pkg)
        self.assertIn("| 角色 | 物质 | 摩尔质量 | 用量 | 摩尔量 | 当量 | 实测/g |", md)
        csv_text = pkg["files"]["composition.csv"]
        self.assertTrue(
            csv_text.splitlines()[0] == "role,name,mw,amount,mmol,equivalents,actual_g")


if __name__ == "__main__":
    unittest.main()
