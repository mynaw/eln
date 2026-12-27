# -*- coding: utf-8 -*-
"""回归：molblock 解析统一入口（Indigo V3000 兼容 + 立体集合剔除）的边界情况。"""
from __future__ import annotations

import unittest

from rdkit import Chem
from rdkit.Chem import AllChem

from app.service import src_import

chem = src_import("chem")


def _mol_v3000() -> str:
    m = Chem.MolFromSmiles("C[C@H](O)CC")
    AllChem.Compute2DCoords(m)
    return Chem.MolToMolBlock(m, forceV3000=True)


def _mol_v2000() -> str:
    m = Chem.MolFromSmiles("C[C@H](O)CC")
    AllChem.Compute2DCoords(m)
    return Chem.MolToMolBlock(m)


class ChemMolblockTest(unittest.TestCase):
    def test_v2000_with_v3000_in_title_still_parses(self):
        lines = _mol_v2000().splitlines()
        lines[0] = "compound V3000 analog"
        self.assertIsNotNone(chem.parse_molblock("\n".join(lines) + "\n"))

    def test_standard_v3000_parses(self):
        self.assertIsNotNone(chem.parse_molblock(_mol_v3000()))

    def test_indigo_two_line_header_v3000_normalized_and_parses(self):
        lines = _mol_v3000().splitlines()
        two_line = "\n".join([lines[0], lines[1]] + lines[3:]) + "\n"
        self.assertIsNotNone(chem.parse_molblock(two_line))

    def test_stereo_collections_removed_but_sgroup_kept(self):
        base = chem._normalize_v3000(_mol_v3000()).splitlines()
        out = []
        for line in base:
            if line.startswith("M  V30 END CTAB"):
                out += [
                    "M  V30 BEGIN COLLECTION",
                    "M  V30 MDLV30/STERAC1 ATOMS=(1 2) GROUP=ABSOLUTE",
                    "M  V30 END COLLECTION",
                    "M  V30 BEGIN COLLECTION",
                    "M  V30 MDLV30/SGROUP1 ATOMS=(1 1)",
                    "M  V30 END COLLECTION",
                ]
            out.append(line)
        block = "\n".join(out) + "\n"
        normalized = chem._normalize_v3000(block)
        self.assertNotIn("STERAC", normalized)
        self.assertIn("SGROUP1", normalized)
        self.assertIsNotNone(chem.parse_molblock(block))


if __name__ == "__main__":
    unittest.main()
