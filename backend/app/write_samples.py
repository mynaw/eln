# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from .service import (guard_unlocked, open_store, purge_deleted_meta, signed_status,
                      structure_fields)
from .write_common import router, _normalize_tags, _normalize_anomer


class SampleIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str
    code: str | None = None
    cas: str | None = None
    smiles: str | None = None
    collection_id: int | None = None
    purity: str | None = None
    state: str | None = None
    location: str | None = None
    amount: float | None = None
    unit: str | None = None
    note: str | None = None
    roles: str | None = None          # 药剂角色标签，逗号分隔（22_ELN 同款）
    anomer: str | None = None         # 端基构型：α / β（导出时可用；空=未填）
    # 库存与安全 / 法规合规（2026-12-13 新增；开源系统 + 中国危化品法规）
    supplier: str | None = None
    batch: str | None = None
    expiry_date: str | None = None
    storage_cond: str | None = None
    opened_date: str | None = None
    stock_min: str | None = None
    hazard: str | None = None
    sds_url: str | None = None
    hazard_class: str | None = None
    control_type: str | None = None
    filing_no: str | None = None
    dual_lock: int | None = None


class SamplePatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str | None = None
    code: str | None = None
    cas: str | None = None
    smiles: str | None = None
    collection_id: int | None = None
    purity: str | None = None
    state: str | None = None
    location: str | None = None
    amount: float | None = None
    unit: str | None = None
    note: str | None = None
    roles: str | None = None
    anomer: str | None = None
    tags: list[dict] | None = None
    supplier: str | None = None
    batch: str | None = None
    expiry_date: str | None = None
    storage_cond: str | None = None
    opened_date: str | None = None
    stock_min: str | None = None
    hazard: str | None = None
    sds_url: str | None = None
    hazard_class: str | None = None
    control_type: str | None = None
    filing_no: str | None = None
    dual_lock: int | None = None


@router.post("/samples")
def create_sample(p: SampleIn) -> dict:
    name = p.name.strip()
    if not name:
        raise HTTPException(400, "药剂名不能为空")
    fields = {k: v for k, v in p.model_dump().items() if v is not None}
    fields.pop("collection_id", None)   # 药剂是全局库，不归属任何反应集合
    fields["name"] = name
    if "anomer" in fields:
        fields["anomer"] = _normalize_anomer(fields["anomer"])
    with open_store() as (st, chem):
        if p.smiles:
            fields.update(structure_fields(chem, p.smiles))
        sid = st.add_sample(**fields)
    return {"ok": True, "id": sid}


@router.patch("/samples/{sid}")
def patch_sample(sid: int, p: SamplePatch) -> dict:
    with open_store() as (st, chem):
        if st.one("SELECT id FROM samples WHERE id=?", (sid,)) is None:
            raise HTTPException(404, "药剂不存在")
        guard_unlocked(st, "sample", sid)
        fields = {k: v for k, v in p.model_dump(exclude_unset=True).items()}
        fields.pop("collection_id", None)   # 药剂是全局库，不归属任何反应集合
        if not fields:
            return {"ok": True}
        if "name" in fields and not (fields["name"] or "").strip():
            raise HTTPException(400, "药剂名不能为空")
        if "anomer" in fields:
            fields["anomer"] = _normalize_anomer(fields["anomer"])
        if fields.get("smiles"):
            fields.update(structure_fields(chem, fields["smiles"]))
        elif "smiles" in fields and not fields["smiles"]:
            fields.update({"smiles": "", "molfile": None, "formula": "", "mw": None})
        if "tags" in fields:
            fields["tags"] = _normalize_tags(fields["tags"] or [])
        with st.transaction():
            st.save_snapshot("sample", sid, "save")     # 改前留一份，可一键恢复
            st.update_sample(sid, **fields)
    return {"ok": True}


@router.delete("/samples/{sid}")
def remove_sample(sid: int) -> dict:
    with open_store() as (st, _):
        row = st.sample(sid)
        if row is None:
            raise HTTPException(404, "药剂不存在")
        guard_unlocked(st, "sample", sid)
        # 样品被反应组成引用时，删除会把 reaction_components.sample_id 置空；
        # 已定稿/已签名的反应不允许因此被间接改写。
        refs = st.q(
            "SELECT DISTINCT r.id, r.title FROM reactions r "
            "JOIN reaction_components c ON c.reaction_id=r.id "
            "WHERE c.sample_id=?", (sid,))
        blocked = [f"反应#{r['id']} {r['title']}" for r in refs
                   if st.is_locked("reaction", r["id"])
                   or signed_status(st, "reaction", r["id"])]
        if blocked:
            raise HTTPException(
                409, "该样品被已定稿/已签名反应引用，请先解锁或移除引用：" +
                "、".join(blocked[:5]))
        # 删除前把药剂名称回填到仍引用它的反应组分 label，避免删除后
        # 组分只剩空名称；已定稿/签名反应前面已阻断。
        name = (row["name"] or "").strip()
        with st.transaction():
            if name:
                st.conn.execute(
                    "UPDATE reaction_components SET label=COALESCE(NULLIF(label,''), ?) "
                    "WHERE sample_id=?", (name, sid))
            st.delete_sample(sid)
            purge_deleted_meta(st, "sample", sid)
    return {"ok": True}


class StructureIn(BaseModel):
    source: str


@router.post("/samples/{sid}/structure")
def set_structure(sid: int, p: StructureIn) -> dict:
    """Ketcher / SMILES 回来都走这里：解析成功才落库。"""
    with open_store() as (st, chem):
        if st.one("SELECT id FROM samples WHERE id=?", (sid,)) is None:
            raise HTTPException(404, "药剂不存在")
        guard_unlocked(st, "sample", sid)
        fields = structure_fields(chem, p.source)
        with st.transaction():
            st.save_snapshot("sample", sid, "save")
            st.update_sample(sid, **fields)
    return {"ok": True, **{k: fields[k] for k in ("smiles", "formula", "mw")}}


# ---------------------------------------------------------------- 反应
