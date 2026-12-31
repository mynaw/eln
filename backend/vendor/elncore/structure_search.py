# -*- coding: utf-8 -*-
"""结构检索：子结构 / 相似度 / 精确 / InChIKey（纯本地 RDKit，无联网）。

检索范围覆盖药剂（samples）与反应绘图（drawings.smiles）；返回统一结构，
前端可直接按 kind + id 跳转详情。
"""
from __future__ import annotations

import re
from functools import lru_cache

from rdkit import Chem, DataStructs
from rdkit.Chem import rdFingerprintGenerator

_INCHIKEY_FULL = re.compile(r"^[A-Z]{14}-[A-Z]{10}-[A-Z]$", re.I)
_INCHIKEY_PREFIX = re.compile(r"^[A-Z]{14}$", re.I)
_FP_GEN = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)


@lru_cache(maxsize=512)
def _mol_from_smiles(smiles: str):
    if not smiles or not smiles.strip():
        return None
    return Chem.MolFromSmiles(smiles.strip())


@lru_cache(maxsize=512)
def _mol_from_molblock(text: str):
    if ("V2000" in text or "V3000" in text) and text.startswith(("\n", "\r")):
        text = "Ketcher" + text
    return Chem.MolFromMolBlock(text, removeHs=False)


def _parse_query(text: str):
    """返回 (kind, value, mol)；kind ∈ molfile|inchikey|smiles。"""
    q = (text or "").strip()
    if not q:
        raise ValueError("请输入 SMILES、InChIKey 或 molfile")
    if len(q) > 20000:
        raise ValueError("查询内容过长")
    if "\n" in q and ("V2000" in q or "V3000" in q or "M  END" in q):
        mol = _mol_from_molblock(q)
        if mol is None:
            raise ValueError("molfile 无法解析")
        return "molfile", Chem.MolToSmiles(mol), mol
    if _INCHIKEY_FULL.match(q) or _INCHIKEY_PREFIX.match(q):
        return "inchikey", q.upper(), None
    mol = _mol_from_smiles(q)
    if mol is None:
        raise ValueError("无法解析为 SMILES 或 InChIKey")
    return "smiles", Chem.MolToSmiles(mol), mol


def _fp(mol):
    return _FP_GEN.GetFingerprint(mol) if mol is not None else None


def _mol_candidates(row: dict) -> list:
    """一条记录对应的可检索分子列表（反应式 SMILES 先按 > 与 . 拆片段）。"""
    text = row.get("smiles") or ""
    parts = [p.strip() for p in re.split(r"[>.]", text) if p.strip() and p.strip() != "*"] if ">" in text else [text.strip()]
    out = []
    seen = set()
    for p in parts:
        if not p:
            continue
        mol = _mol_from_smiles(p)
        if mol is None and row.get("molfile") and len(parts) == 1:
            mol = _mol_from_molblock(row["molfile"])
        if mol is not None:
            key = Chem.MolToSmiles(mol)
            if key not in seen:
                seen.add(key)
                out.append(mol)
    return out


def _candidates(conn) -> list[dict]:
    """从只读连接取所有可检索的结构记录。"""
    out: list[dict] = []
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(samples)")}
        sel = "id, name, code, smiles, inchikey, formula, mw"
        if "molfile" in cols:
            sel += ", molfile"
        for r in conn.execute(f"SELECT {sel} FROM samples"):
            d = dict(r)
            d["kind"] = "sample"
            out.append(d)
    except Exception:                            # noqa: BLE001
        pass
    try:
        for r in conn.execute(
            "SELECT d.id, d.owner_type, d.owner_id, d.title, d.smiles, "
            "r.title AS r_title, r.code AS r_code "
            "FROM drawings d LEFT JOIN reactions r ON r.id = d.owner_id "
            "WHERE d.owner_type='reaction' AND d.smiles IS NOT NULL AND d.smiles<>''"
        ):
            d = dict(r)
            d["kind"] = "reaction"
            d["name"] = d.get("r_title") or d.get("title") or f"反应 {d['owner_id']}"
            d["code"] = d.get("r_code") or ""
            out.append(d)
    except Exception:                            # noqa: BLE001
        pass
    return out


def search(conn, query: str, mode: str = "substructure",
           threshold: float = 0.6, limit: int = 100) -> list[dict]:
    """执行结构检索。

    mode: substructure | similarity | exact | inchikey
    """
    if mode not in ("substructure", "similarity", "exact", "inchikey"):
        raise ValueError("未知检索模式：" + mode)
    qkind, qval, qmol = _parse_query(query)
    if mode == "inchikey" and qkind != "inchikey":
        raise ValueError("InChIKey 检索需要输入标准 InChIKey（14 位前缀或 27 位全码）")
    if mode != "inchikey" and qmol is None:
        raise ValueError("InChIKey 不能用于结构检索，请选择「InChIKey 精确」模式")

    qfp = _fp(qmol) if qmol is not None else None
    hits: list[dict] = []
    for row in _candidates(conn):
        score = 0.0
        if mode == "inchikey":
            ik = (row.get("inchikey") or "").upper()
            if not ik:
                continue
            if ik == qval or ik.startswith(qval.split("-")[0]):
                score = 1.0
            else:
                continue
        else:
            mols = _mol_candidates(row)
            if not mols:
                continue
            if mode == "exact":
                if ((row.get("inchikey") or "").upper() == qval or
                        any(Chem.MolToSmiles(m) == qval for m in mols)):
                    score = 1.0
                else:
                    continue
            elif mode == "substructure":
                if not any(m.HasSubstructMatch(qmol) for m in mols):
                    continue
                score = 1.0
            else:
                score = max(DataStructs.TanimotoSimilarity(qfp, _fp(m)) for m in mols)
                if score < threshold:
                    continue
        hits.append({
            "kind": row["kind"],
            # 反应结果以 reaction.id 作为 id，前端才能直接跳转详情
            "id": row.get("owner_id") if row["kind"] == "reaction" else row["id"],
            "drawing_id": row["id"] if row["kind"] == "reaction" else None,
            "owner_id": row.get("owner_id"),
            "name": row.get("name") or "",
            "code": row.get("code") or "",
            "smiles": row.get("smiles") or "",
            "inchikey": row.get("inchikey") or "",
            "formula": row.get("formula") or "",
            "mw": row.get("mw"),
            "score": round(score, 4),
        })
    # 反应按 id 去重，保留最高分
    best: dict[tuple[str, int], dict] = {}
    for h in hits:
        key = (h["kind"], h["owner_id"] if h["kind"] == "reaction" else h["id"])
        if key not in best or h["score"] > best[key]["score"]:
            best[key] = h
    out = sorted(best.values(), key=lambda x: (-x["score"], x["kind"], x["id"]))
    return out[: max(1, min(limit, 500))]
