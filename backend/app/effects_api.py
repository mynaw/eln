# -*- coding: utf-8 -*-
"""电子效应可视化：诱导（σ）着色、共轭（π）高亮、以及 22_ELN 基团表结论。

颜色口径
  * 诱导：Gasteiger 电荷 → 红（电子云密度高，δ−）↔ 蓝（δ+）；深色 = 偏移更大
  * 共轭：RDKit 判定为共轭的键画成琥珀色，共轭原子淡黄底
  * 基团结论（σm/σp、-I/+I、-M/+M、定位规则）来自 22_ELN 的 effects 引擎，
    只认表内精确命中的取代基，不推断。

注意：颜色是「电子云分布示意」，不是量化计算结果；教学中用来指方向，
不要拿颜色深浅当数值比较。
"""
from __future__ import annotations

import math

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from rdkit import Chem
from rdkit.Chem import rdDepictor, rdPartialCharges
from rdkit.Chem.Draw import rdMolDraw2D

from . import chemview
from .service import open_store, src_import

router = APIRouter(prefix="/api/effects")

RED = (0.84, 0.26, 0.26)
BLUE = (0.16, 0.42, 0.82)
AMBER = (0.96, 0.62, 0.05)
PURPLE = (0.48, 0.36, 0.72)
NEUTRAL = (0.86, 0.87, 0.89)


def _alpha(rgb: tuple[float, float, float], a: float):
    return (rgb[0], rgb[1], rgb[2], a)


def _load_mol(chem, row):
    mol = chem.mol_from_record(row)
    if mol is None:
        raise HTTPException(400, "这条记录没有可解析的结构")
    return mol


def _index_map(mol: Chem.Mol, row) -> Chem.Mol:
    """把分子对齐到数据库里的原子编号（molfile 原样保存时编号一致，SMILES 重新解析时也一致）。"""
    return mol


@router.get("/sample/{sid}")
def effects_info(sid: int) -> dict:
    with open_store(write=False) as (st, chem):
        row = st.sample(sid)
        if row is None:
            raise HTTPException(404, "药剂不存在")
        smiles = row["smiles"] or ""
        if not smiles and row["molfile"]:
            mol = chem.mol_from_record(row)
            smiles = Chem.MolToSmiles(mol) if mol else ""
        result = {"available": False, "smiles": smiles, "name": row["name"], "groups": [],
                  "message": ""}
        if not smiles:
            result["message"] = "没有结构"
            return result

        try:
            effects = src_import("effects")
        except Exception as exc:                      # noqa: BLE001
            result["message"] = f"电子效应引擎不可用：{exc}"
            return result

        ok, info = effects.available()
        result["available"] = bool(ok)
        result["message"] = "" if ok else str(info)
        if not ok:
            return result

        groups = []
        for hit in effects.scan_molecule(smiles):
            rec = hit.get("rec") or {}
            atoms = sorted(int(a) for a in (hit.get("atoms") or []))
            groups.append({
                "name": rec.get("name") or "",
                "fragment": hit.get("fragment") or "",
                "atoms": atoms,
                "cls": rec.get("cls") or "",
                "sp": rec.get("sp"),
                "sm": rec.get("sm"),
                "sp_plus": rec.get("sp_plus"),
                "ind": rec.get("ind") or "",
                "mes": rec.get("mes") or "",
                "dominant": rec.get("dominant") or "",
                "aromatic": rec.get("aromatic") or "",
                "note": rec.get("note") or "",
            })
        result["groups"] = groups
        return result


def _gasteiger_colors(mol: Chem.Mol):
    rdPartialCharges.ComputeGasteigerCharges(mol)
    atoms, colors, radii = [], {}, {}
    for atom in mol.GetAtoms():
        try:
            q = float(atom.GetProp("_GasteigerCharge"))
        except (KeyError, ValueError):
            continue
        if not math.isfinite(q):
            continue
        # 只标注电荷明显偏移的原子，否则整张图都是色块、结构看不清
        if abs(q) < 0.08 and atom.GetSymbol() not in ("O", "N", "F", "Cl", "Br", "I", "S", "P"):
            continue
        t = min(1.0, abs(q) / 0.35)
        base = RED if q < 0 else BLUE
        mix = 0.40 + 0.55 * t
        color = tuple(base[i] * mix + NEUTRAL[i] * (1 - mix) for i in range(3))
        idx = atom.GetIdx()
        atoms.append(idx)
        colors[idx] = _alpha(color, 0.55)
        radii[idx] = 0.34
    return atoms, colors, radii


def _conjugated(mol: Chem.Mol):
    atoms, bonds = set(), []
    for bond in mol.GetBonds():
        if bond.GetIsConjugated() or bond.GetIsAromatic():
            bonds.append(bond.GetIdx())
            atoms.add(bond.GetBeginAtomIdx())
            atoms.add(bond.GetEndAtomIdx())
    return sorted(atoms), bonds


@router.get("/sample/{sid}/svg")
def effects_svg(sid: int, mode: str = Query("inductive"),
                highlight: str | None = None,
                w: int = Query(620, ge=200, le=1400),
                h: int = Query(420, ge=160, le=1000),
                request: Request = None) -> Response:
    mode = mode if mode in ("inductive", "conjugated", "both") else "inductive"
    with open_store(write=False) as (st, chem):
        row = st.sample(sid)
        if row is None:
            raise HTTPException(404, "药剂不存在")
        # 2026-12-19：加 ETag——反复切换诱导/共轭模式时，同一分子不该每次重算
        # Gasteiger 电荷 + 重渲染。ETag 含 molfile/smiles + mode + highlight + 尺寸，
        # 命中 304 直接返回，省掉 RDKit 渲染开销。
        mol_src = row["molfile"] or row["smiles"] or ""
        tag = chemview.etag("eff", sid, mol_src, mode, highlight, w, h)
        headers = {"Cache-Control": "no-cache", "ETag": tag}
        if request is not None and request.headers.get("if-none-match") == tag:
            return Response(status_code=304, headers=headers)
        mol = _load_mol(chem, row)

    mol = Chem.Mol(mol)
    rdDepictor.Compute2DCoords(mol)

    hi_atoms: list[int] = []
    atom_colors: dict[int, tuple] = {}
    radii: dict[int, float] = {}
    hi_bonds: list[int] = []
    bond_colors: dict[int, tuple] = {}

    if mode in ("inductive", "both"):
        a, c, r = _gasteiger_colors(mol)
        hi_atoms += a
        atom_colors.update(c)
        radii.update(r)

    if mode in ("conjugated", "both"):
        ca, cb = _conjugated(mol)
        for idx in ca:
            if idx not in atom_colors:
                hi_atoms.append(idx)
                atom_colors[idx] = _alpha(AMBER, 0.22)
                radii[idx] = 0.30
        for bidx in cb:
            bond_colors[bidx] = _alpha(AMBER, 0.75)
        hi_bonds += cb

    if highlight:
        try:
            picked = [int(x) for x in highlight.split(",") if x.strip()]
        except ValueError:
            picked = []
        for idx in picked:
            if 0 <= idx < mol.GetNumAtoms():
                if idx not in hi_atoms:
                    hi_atoms.append(idx)
                atom_colors[idx] = _alpha(PURPLE, 0.35)
                radii[idx] = 0.48
        pset = set(picked)
        for bond in mol.GetBonds():
            if bond.GetBeginAtomIdx() in pset and bond.GetEndAtomIdx() in pset:
                if bond.GetIdx() not in hi_bonds:
                    hi_bonds.append(bond.GetIdx())
                bond_colors[bond.GetIdx()] = _alpha(PURPLE, 0.65)

    drawer = rdMolDraw2D.MolDraw2DSVG(int(w), int(h))
    opts = drawer.drawOptions()
    opts.bondLineWidth = 2
    opts.scaleBondWidth = True
    opts.padding = 0.10
    opts.clearBackground = True
    opts.addStereoAnnotation = True
    opts.minFontSize = 9
    opts.maxFontSize = 34
    rdMolDraw2D.PrepareAndDrawMolecule(
        drawer, mol,
        highlightAtoms=hi_atoms or None,
        highlightAtomColors=atom_colors or None,
        highlightAtomRadii=radii or None,
        highlightBonds=hi_bonds or None,
        highlightBondColors=bond_colors or None,
    )
    drawer.FinishDrawing()
    svg = drawer.GetDrawingText()
    return Response(content=svg, media_type="image/svg+xml; charset=utf-8",
                    headers=headers)
