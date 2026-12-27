# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

from collections import Counter
import threading
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from .chemview import _chem
from .service import guard_unlocked, open_store, require_owner
from .write_common import router


class ComponentIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    role: str = "反应物"
    mw: float | None = None
    sample_id: int | None = None
    label: str | None = None
    equivalents: float | None = None
    amount: float | None = None
    unit: str | None = None
    actual: float | None = None


class ComponentPatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    role: str | None = None
    mw: float | None = None
    sample_id: int | None = None
    label: str | None = None
    equivalents: float | None = None
    amount: float | None = None
    unit: str | None = None
    actual: float | None = None


class SchemeIn(BaseModel):
    smiles: str


@router.post("/reactions/{rid}/components/from-scheme")
def components_from_scheme(rid: int, p: SchemeIn) -> dict:
    """从反应式 SMILES 自动建组分并填摩尔质量。

    支持 反应物>>产物 与 反应物>试剂>产物 两种形式；同一分子多次出现
    会按次数建多条组分。已手动建立的组分（含通过 sample_id 关联的样品）
    不会被修改；自动组分带 source='scheme' 标记，重新保存反应式时只
    调整这些自动行：保留仍需要的、清理已过期的、补足差额。
    """
    from rdkit import Chem                      # 延迟导入：无 RDKit 时不影响其它接口
    from rdkit.Chem import Descriptors

    text = (p.smiles or "").strip()
    parts = text.split(">")
    if len(parts) != 3:
        raise HTTPException(
            400, "不是反应式 SMILES（应为 反应物>>产物 或 反应物>试剂>产物）")
    left, mid, right = parts
    invalid: list[str] = []

    def parse(side: str, role: str) -> list[tuple[str, str, float]]:
        out: list[tuple[str, str, float]] = []
        for frag in side.split("."):
            frag = frag.strip()
            if not frag:
                continue
            mol = Chem.MolFromSmiles(frag)
            if mol is None:
                invalid.append(frag)
                continue
            canon = Chem.MolToSmiles(mol)
            mw = round(float(Descriptors.MolWt(mol)), 3)
            out.append((role, canon, mw))
        return out

    items = parse(left, "反应物")
    items += parse(mid, "试剂")
    items += parse(right, "产物")
    if not items:
        detail = "反应式两侧没有可识别的结构"
        if invalid:
            detail += "：" + "、".join(invalid[:5])
        raise HTTPException(400, detail)

    desired = Counter((role, canon) for role, canon, _mw in items)
    mw_by_key = {(role, canon): mw for role, canon, mw in items}

    def canon_from(smiles: str | None = None, molfile: str | None = None) -> str | None:
        mol = None
        if smiles:
            mol = Chem.MolFromSmiles(smiles)
        if mol is None and molfile:
            try:
                mol = _chem().parse_molblock(molfile, sanitize=True, removeHs=False)
            except Exception:                 # noqa: BLE001
                mol = None
        return Chem.MolToSmiles(mol) if mol is not None else None

    with open_store() as (st, _):
        if st.one("SELECT id FROM reactions WHERE id=?", (rid,)) is None:
            raise HTTPException(404, "反应不存在")
        guard_unlocked(st, "reaction", rid)
        removed = 0
        added: list[dict] = []
        with st.transaction():
            st.save_snapshot("reaction", rid, "save")
            rows = st.q(
                "SELECT c.id, c.role, c.label, c.source, c.sample_id, "
                "s.smiles AS s_smiles, s.molfile AS s_molfile "
                "FROM reaction_components c LEFT JOIN samples s ON s.id=c.sample_id "
                "WHERE c.reaction_id=? ORDER BY c.id", (rid,))
            manual_counts: Counter = Counter()
            scheme_rows: dict[tuple[str, str], list[int]] = {}
            for r in rows:
                if r["source"] == "scheme":
                    key = (r["role"], r["label"] or "")
                    scheme_rows.setdefault(key, []).append(r["id"])
                    continue
                canon = canon_from(r["s_smiles"], r["s_molfile"])
                if not canon and r["label"]:
                    canon = canon_from(r["label"])
                if canon:
                    manual_counts[(r["role"], canon)] += 1

            # 只调整来源为 scheme 的旧自动行：多余的删掉，仍需要的保留
            for key, ids in scheme_rows.items():
                need = max(0, desired.get(key, 0) - manual_counts.get(key, 0))
                keep = min(len(ids), need)
                for cid in ids[keep:]:
                    st.run("DELETE FROM reaction_components WHERE id=?", (cid,))
                    removed += 1
            # 补足差额；同一分子出现多次时按次数建多条
            for key, wanted in desired.items():
                need = max(0, wanted - manual_counts.get(key, 0))
                have = min(len(scheme_rows.get(key, [])), need)
                role, canon = key
                for _ in range(need - have):
                    st.add_component(rid, role=role, label=canon,
                                     mw=mw_by_key[key], source="scheme")
                    added.append({"role": role, "label": canon,
                                  "mw": mw_by_key[key]})
    out = {"ok": True, "added": len(added), "removed": removed,
           "items": added, "invalid": invalid}
    if invalid:
        out["warnings"] = ["无法解析的片段：" + "、".join(invalid)]
    return out


@router.post("/reactions/{rid}/components")
def add_component(rid: int, p: ComponentIn) -> dict:
    with open_store() as (st, _):
        require_owner(st, "reaction", rid)
        guard_unlocked(st, "reaction", rid)
        fields = {k: v for k, v in p.model_dump().items() if v is not None}
        fields.setdefault("role", "反应物")
        with st.transaction():
            st.save_snapshot("reaction", rid, "save")
            cid = st.add_component(rid, **fields)
    return {"ok": True, "id": cid}


@router.patch("/components/{cid}")
def patch_component(cid: int, p: ComponentPatch) -> dict:
    with open_store() as (st, _):
        row = st.one("SELECT reaction_id FROM reaction_components WHERE id=?", (cid,))
        if row is None:
            raise HTTPException(404, "组分不存在")
        guard_unlocked(st, "reaction", row["reaction_id"])
        fields = {k: v for k, v in p.model_dump(exclude_unset=True).items()}
        if fields:
            # 用户手动改过的自动组分转为手动组分，之后不再被反应式同步清理
            fields["source"] = None
            with st.transaction():
                st.save_snapshot("reaction", row["reaction_id"], "save")
                st.update_component(cid, **fields)
    return {"ok": True}


@router.delete("/components/{cid}")
def remove_component(cid: int) -> dict:
    with open_store() as (st, _):
        row = st.one("SELECT reaction_id FROM reaction_components WHERE id=?", (cid,))
        if row is None:
            return {"ok": True}
        guard_unlocked(st, "reaction", row["reaction_id"])
        with st.transaction():
            st.save_snapshot("reaction", row["reaction_id"], "save")
            st.delete_component(cid)
    return {"ok": True}


# ---------------------------------------------------------------- 附件

# 单个附件 ≤64MB 直接上传；>64MB 改为授权制：先申请一次性 token（仅本次有效、
# 可重复申请），上传时带上 token；>512MB 为硬上限（防极端请求把内存打爆）。
ATTACH_LIMIT_BYTES = 64 * 1024 * 1024
ATTACH_HARD_LIMIT_BYTES = 512 * 1024 * 1024
_UPLOAD_AUTH_TTL = 120.0
_UPLOAD_AUTH_MAX = 256
_UPLOAD_LOCK = threading.Lock()
_UPLOAD_AUTHS: dict[str, dict] = {}
