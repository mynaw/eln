# -*- coding: utf-8 -*-
"""端基构型（α/β）：结构推定、手动覆盖、导出显示（MD/PDF/DOCX/SDF/打印页）。

所有请求走 test_security 建立的临时库/临时 ELN_DATA，不碰生产库。
"""
from __future__ import annotations

import base64
import io
import unittest

from fastapi.testclient import TestClient
from rdkit import Chem
from rdkit.Chem import AllChem

from app.main import app
from app.service import src_import

anomer = src_import("anomer")

BETA_GLU = "OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O"
ALPHA_GLU = "OC[C@H]1O[C@H](O)[C@H](O)[C@@H](O)[C@@H]1O"
BETA_URI = "O=c1ccn([C@@H]2O[C@H](CO)[C@@H](O)[C@H]2O)c(=O)[nH]1"
ALPHA_URI = "O=c1ccn([C@H]2O[C@H](CO)[C@@H](O)[C@H]2O)c(=O)[nH]1"


class AnomerDetectTest(unittest.TestCase):
    def test_known_sugars(self):
        cases = [
            (BETA_GLU, "β"),
            (ALPHA_GLU, "α"),
            (BETA_URI, "β"),
            (ALPHA_URI, "α"),
            ("CO[C@@H]1O[C@H](CO)[C@@H](O)[C@H](O)[C@H]1O", "β"),
            ("CO[C@H]1O[C@H](CO)[C@@H](O)[C@H](O)[C@H]1O", "α"),
            # 非糖 / 酮糖 / 双糖（多端基中心）不猜
            ("C[C@H](O)C(=O)O", ""),
            ("OC[C@H]1O[C@](O)(CO)[C@@H](O)[C@@H]1O", ""),
            ("OC[C@H]1O[C@@H](O[C@H]2[C@H](O)[C@@H](O)[C@@H](CO)O[C@@H]2O)"
             "[C@H](O)[C@@H](O)[C@@H]1O", ""),
        ]
        for smi, expected in cases:
            with self.subTest(smi=smi):
                self.assertEqual(anomer.detect(Chem.MolFromSmiles(smi)), expected)

    def test_manual_overrides_auto(self):
        row = {"smiles": BETA_GLU, "molfile": None}
        self.assertEqual(anomer.resolve(row), ("β", "β（推定）"))
        row["anomer"] = "α"
        self.assertEqual(anomer.resolve(row), ("α", "α"))
        self.assertEqual(anomer.resolve({"smiles": "CCO"}), ("", ""))
        # 库里的非法值当未填写，不报错
        self.assertEqual(anomer.resolve({"smiles": "CCO", "anomer": "x"}), ("", ""))

    def test_glycosyl_halide_and_indigo_v3000(self):
        """糖基卤苷端基连 Br 也判 α/β；detect_record 走 parse_molblock 兼容 Indigo V3000。"""
        alpha_br = ("C1=CC=C(C=C1)C(=O)OC[C@@H]2[C@H]([C@@H]"
                    "([C@H](O2)Br)F)OC(=O)C3=CC=CC=C3")
        beta_ura = ("F[C@H]1[C@H](OC(C2=CC=CC=C2)=O)[C@@H]"
                    "(COC(C3=CC=CC=C3)=O)O[C@H]1N4C(NC(C=C4)=O)=O")
        self.assertEqual(anomer.detect(Chem.MolFromSmiles(alpha_br)), "α")
        self.assertEqual(anomer.detect(Chem.MolFromSmiles(beta_ura)), "β")
        # L-糖：α=trans、β=cis 与 D-糖一致（不依赖 D/L）
        self.assertEqual(anomer.detect(Chem.MolFromSmiles(
            "OC[C@@H]1O[C@@H](O)[C@@H](O)[C@H](O)[C@H]1O")), "α")
        self.assertEqual(anomer.detect(Chem.MolFromSmiles(
            "OC[C@@H]1O[C@H](O)[C@@H](O)[C@H](O)[C@H]1O")), "β")

        # Indigo 2 行头 V3000 + STERAC1 集合 → detect_record 仍应判 α
        m = Chem.MolFromSmiles(alpha_br)
        AllChem.Compute2DCoords(m)
        lines = Chem.MolToMolBlock(m, forceV3000=True).splitlines()
        indigo = "\n".join([lines[0], lines[1]] + lines[3:]) + "\n"
        self.assertEqual(anomer.detect_record({"molfile": indigo}), "α")


class AnomerExportTest(unittest.TestCase):
    def test_api_patch_and_exports(self):
        client = TestClient(app)
        r = client.post("/api/samples", json={"name": "β-D-葡萄糖-端基测试", "smiles": BETA_GLU})
        self.assertEqual(r.status_code, 200, r.text)
        sid = r.json()["id"]

        # 列表与详情都带 anomer 字段
        lst = client.get("/api/samples").json()
        item = next(x for x in lst if x["id"] == sid)
        self.assertIn("anomer", item)
        self.assertIn("anomer", client.get(f"/api/samples/{sid}").json()["record"])

        # 未手动填写 → MD 中给出「推定」
        md_url = f"/api/export/record/sample/{sid}?fmt=md"
        md = client.get(md_url).text
        self.assertIn("端基构型：β（推定）", md)

        # 手动改 α（手写 alpha 也接受并归一化）
        r = client.patch(f"/api/samples/{sid}", json={"anomer": "alpha"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(client.get(f"/api/samples/{sid}").json()["record"]["anomer"], "α")

        md = client.get(md_url).text
        self.assertIn("端基构型：α", md)
        self.assertNotIn("（推定）", md)

        # PDF：字段行 + 结构图说明
        pdf = client.get(f"/api/export/record/sample/{sid}?fmt=pdf")
        self.assertEqual(pdf.status_code, 200, pdf.text[:200])
        from pypdf import PdfReader
        txt = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf.content)).pages)
        self.assertIn("端基构型：α", txt)

        # DOCX：表格字段 + 图注
        docx = client.get(f"/api/export/record/sample/{sid}?fmt=docx")
        self.assertEqual(docx.status_code, 200)
        from docx import Document
        doc = Document(io.BytesIO(docx.content))
        all_text = "\n".join(p.text for p in doc.paragraphs)
        all_text += "\n" + "\n".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
        self.assertIn("端基构型", all_text)
        self.assertIn("端基构型：α", all_text)

        # 打印页
        page = client.get(f"/print/sample/{sid}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("端基构型", page.text)
        self.assertIn(">α<", page.text)

        # SDF 属性
        sdf = client.get("/api/export/sdf")
        self.assertEqual(sdf.status_code, 200)
        self.assertIn("anomer", sdf.text)
        self.assertIn("α", sdf.text)

        # 非法值被拒
        bad = client.patch(f"/api/samples/{sid}", json={"anomer": "gamma"})
        self.assertEqual(bad.status_code, 400)
        self.assertIn("α 或 β", bad.json()["detail"])

        # 清空 → 回到自动推定
        r = client.patch(f"/api/samples/{sid}", json={"anomer": ""})
        self.assertEqual(r.status_code, 200)
        self.assertIn("端基构型：β（推定）", client.get(md_url).text)

    def test_v2000_molfile_import_and_export(self):
        client = TestClient(app)
        mol = Chem.MolFromSmiles(BETA_GLU)
        AllChem.Compute2DCoords(mol)
        Chem.WedgeMolBonds(mol, mol.GetConformer())
        lines = Chem.MolToMolBlock(mol, forceV3000=False).splitlines()
        lines[0] = "beta-D-glucopyranose-v2000-test"
        block = "\n".join(lines) + "\n"
        self.assertIn("V2000", block)
        r = client.post("/api/import/sdf", json={
            "name": "glucose.mol",
            "b64": base64.b64encode(block.encode("ascii")).decode("ascii"),
        })
        self.assertEqual(r.status_code, 200, r.text)
        samples = client.get("/api/samples", params={"q": "beta-D-glucopyranose"}).json()
        self.assertTrue(samples)
        sid = samples[0]["id"]
        md = client.get(f"/api/export/record/sample/{sid}?fmt=md").text
        self.assertIn("端基构型：β（推定）", md)
        page = client.get(f"/print/sample/{sid}").text
        self.assertIn("端基构型", page)
        self.assertIn("β（推定）", page)


if __name__ == "__main__":
    unittest.main()
