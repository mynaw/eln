# -*- coding: utf-8 -*-
"""合成路线分析（对标 Phoenix ELN 的 Synthetic Connections）。

判据：反应 A 的某个产物分子 == 反应 B 的某个反应物分子（规范 SMILES 精确匹配），
即 A → B 相连。用现有 drawings 表里 kind=scheme 的 SMILES，不改数据结构。

只做只读查询；结果按库版本缓存（drawings/reactions 的 updated 变了就重算）。
"""
from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from .api import get_conn

router = APIRouter(prefix="/api/routes")

_lock = threading.Lock()
_cache_key: tuple | None = None
_cache: dict[str, Any] = {}

# 反应指纹缓存（same-reaction / search-reactions 共用）：全库 RDKit 解析较慢，
# 记录多时每次请求重算会卡；按 drawings/reactions 的 stamp 失效。
_fp_key: tuple | None = None
_fp_cache: list[dict] | None = None


def _mols(text: str) -> set[str]:
    """把反应式一侧（SMILES，点号分隔）转成规范 SMILES 集合。"""
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    out: set[str] = set()
    for part in text.split("."):
        part = part.strip()
        if not part:
            continue
        m = Chem.MolFromSmiles(part)
        if m is None:
            continue
        # 清掉映射号，否则同一分子带不同 atom map 会被当成不同分子
        for atom in m.GetAtoms():
            if atom.GetAtomMapNum():
                atom.SetAtomMapNum(0)
        smi = Chem.MolToSmiles(m)
        if smi:
            out.add(smi)
    return out


def _collect(conn) -> list[dict]:
    """取所有 scheme 绘制，解析出反应物/产物分子集合。"""
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdChemReactions

    RDLogger.DisableLog("rdApp.*")
    rows = conn.execute(
        "SELECT d.id, d.owner_id, r.code, r.title, r.yield_pct, d.smiles "
        "FROM drawings d JOIN reactions r ON r.id = d.owner_id "
        "WHERE d.owner_type='reaction' AND d.smiles LIKE '%>%>%' "
        "ORDER BY r.id"
    ).fetchall()
    out = []
    for row in rows:
        did, rid, code, title, yld, smi = row
        try:
            rxn = rdChemReactions.ReactionFromSmarts(smi)
            reactants: set[str] = set()
            products: set[str] = set()
            for m in rxn.GetReactants():
                mm = Chem.Mol(m)
                for a in mm.GetAtoms():
                    if a.GetAtomMapNum():
                        a.SetAtomMapNum(0)
                s = Chem.MolToSmiles(mm)
                if s:
                    reactants.add(s)
            for m in rxn.GetProducts():
                mm = Chem.Mol(m)
                for a in mm.GetAtoms():
                    if a.GetAtomMapNum():
                        a.SetAtomMapNum(0)
                s = Chem.MolToSmiles(mm)
                if s:
                    products.add(s)
        except Exception:                            # noqa: BLE001  坏 SMILES 跳过
            continue
        out.append({
            "drawing_id": did, "reaction_id": rid, "code": code or "",
            "title": title or "", "yield_pct": yld,
            "reactants": sorted(reactants), "products": sorted(products),
        })
    return out


def _build(conn) -> dict:
    nodes = _collect(conn)
    by_id = {n["reaction_id"]: n for n in nodes}

    # 建边：A 的产物 ∩ B 的反应物
    edges: list[dict] = []
    upstream: dict[int, list[dict]] = {}
    downstream: dict[int, list[dict]] = {}
    for a in nodes:
        for b in nodes:
            if a["reaction_id"] == b["reaction_id"]:
                continue
            shared = set(a["products"]) & set(b["reactants"])
            if not shared:
                continue
            edge = {
                "from": a["reaction_id"], "to": b["reaction_id"],
                "from_code": a["code"], "to_code": b["code"],
                "shared": [s[:60] for s in sorted(shared)[:3]],
            }
            edges.append(edge)
            downstream.setdefault(a["reaction_id"], []).append(edge)
            upstream.setdefault(b["reaction_id"], []).append(edge)

    return {
        "nodes": [
            {"id": n["reaction_id"], "drawing_id": n["drawing_id"],
             "code": n["code"], "title": n["title"], "yield_pct": n["yield_pct"],
             "n_reactants": len(n["reactants"]), "n_products": len(n["products"])}
            for n in nodes
        ],
        "edges": edges,
        "upstream": {str(k): v for k, v in upstream.items()},
        "downstream": {str(k): v for k, v in downstream.items()},
    }


def _reaction_fingerprints(conn) -> list[dict]:
    """每个反应的规范化反应式 + 分子集合，供分组与子结构搜索。

    用 ReactionToSmiles 得到 canonical 反应式作为「相同反应」的判据。
    2026-12-19：结果按 stamp 缓存——全库 RDKit 解析较慢，记录多时每次重算会卡。
    """
    global _fp_key, _fp_cache
    stamp = _cache_stamp(conn)
    with _lock:
        if _fp_key == stamp and _fp_cache is not None:
            return _fp_cache
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdChemReactions

    RDLogger.DisableLog("rdApp.*")
    rows = conn.execute(
        "SELECT d.owner_id, r.code, r.title, r.yield_pct, d.smiles "
        "FROM drawings d JOIN reactions r ON r.id=d.owner_id "
        "WHERE d.owner_type='reaction' AND d.smiles LIKE '%>%>%' ORDER BY r.id"
    ).fetchall()
    out = []
    for rid, code, title, yld, smi in rows:
        try:
            rxn = rdChemReactions.ReactionFromSmarts(smi)
            canon = rdChemReactions.ReactionToSmiles(rxn)
            def mols(side):
                result = []
                for m in side:
                    mm = Chem.Mol(m)
                    # 反应模板分子未经 sanitize，子结构匹配前必须算隐式价
                    mm.UpdatePropertyCache(strict=False)
                    result.append(mm)
                return result
            reactants = mols(rxn.GetReactants())
            products = mols(rxn.GetProducts())
            molecules = reactants + products
        except Exception:                            # noqa: BLE001
            continue
        out.append({"id": rid, "code": code or "", "title": title or "",
                    "yield_pct": yld, "canonical": canon, "molecules": molecules,
                    "n_reactants": len(reactants)})
    with _lock:
        _fp_cache, _fp_key = out, stamp
    return out


@router.get("/same-reaction/{rid}")
def same_reaction(rid: int, conn=Depends(get_conn)) -> dict:
    """相同反应式的所有实验，按产率降序（Phoenix Experiment Context）。"""
    items = _reaction_fingerprints(conn)
    me = next((x for x in items if x["id"] == rid), None)
    if me is None:
        # 未绘制反应式是正常状态，不是接口错误：返回 200 + 空结果，避免页面控制台刷 404
        return {"ok": True, "canonical": None, "experiments": []}
    group = [x for x in items if x["canonical"] == me["canonical"]]
    group.sort(key=lambda x: (x["yield_pct"] is not None, x["yield_pct"] or 0), reverse=True)
    return {
        "ok": True, "canonical": me["canonical"],
        "experiments": [
            {"id": x["id"], "code": x["code"], "title": x["title"], "yield_pct": x["yield_pct"]}
            for x in group
        ],
    }


@router.get("/search")
def search_reactions(smarts: str = "", conn=Depends(get_conn)) -> dict:
    """反应级子结构搜索：在反应物/产物里匹配 SMARTS 或 SMILES。"""
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    if not smarts.strip():
        return {"ok": True, "query": smarts, "hits": []}
    q = None
    for loader in (Chem.MolFromSmarts, Chem.MolFromSmiles):
        try:
            q = loader(smarts)
        except Exception:                            # noqa: BLE001
            q = None
        if q is not None:
            break
    if q is None:
        raise HTTPException(400, "无效的 SMARTS / SMILES")

    hits = []
    for x in _reaction_fingerprints(conn):
        matched = []
        for idx, mol in enumerate(x["molecules"]):
            try:
                if mol.HasSubstructMatch(q):
                    matched.append("reactant" if idx < x["n_reactants"] else "product")
            except Exception:                        # noqa: BLE001
                continue
        if matched:
            hits.append({"id": x["id"], "code": x["code"], "title": x["title"],
                         "yield_pct": x["yield_pct"], "where": sorted(set(matched))})
    return {"ok": True, "query": smarts, "hits": hits}


def _cache_stamp(conn) -> tuple:
    try:
        # 缓存键 = 库路径 + 库内修订号。修订号由 reactions/drawings 上的触发器
        # 在每次 INSERT/UPDATE/DELETE 时原子递增（store._migrate_rev 建立），
        # 不再依赖分钟精度的 updated，也不再受行数不变的同分钟编辑影响。
        dbl = conn.execute("PRAGMA database_list").fetchone()
        db_id = dbl[2] if dbl else ""
        rev = conn.execute(
            "SELECT value FROM meta WHERE key='data_rev'").fetchone()
        return (db_id, str(rev[0]) if rev else "0")
    except Exception:                                # noqa: BLE001
        return ()


@router.get("")
def all_routes(conn=Depends(get_conn)) -> dict:
    """全库合成路线：节点 + 边 + 上下游。带缓存。"""
    global _cache_key, _cache
    stamp = _cache_stamp(conn)
    with _lock:
        if _cache_key == stamp and _cache:
            return _cache
        result = _build(conn)
        result["ok"] = True
        result["cached"] = False
        _cache, _cache_key = result, stamp
        return result


@router.get("/reaction/{rid}")
def reaction_route(rid: int, conn=Depends(get_conn)) -> dict:
    """单个反应的上下游（直达）。"""
    global _cache_key, _cache
    stamp = _cache_stamp(conn)
    with _lock:
        if _cache_key != stamp or not _cache:
            _cache, _cache_key = _build(conn), stamp
    up = _cache.get("upstream", {}).get(str(rid), [])
    down = _cache.get("downstream", {}).get(str(rid), [])
    node = next((n for n in _cache.get("nodes", []) if n["id"] == rid), None)
    if node is None:
        # 未绘制反应式是正常状态，返回 200 + 空上下游，前端按「无路线」隐藏卡片
        return {"ok": True, "node": None, "upstream": [], "downstream": []}
    return {"ok": True, "node": node, "upstream": up, "downstream": down}
