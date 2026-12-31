# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

import os
import shutil
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from .service import (guard_unlocked, inchikey_from, open_store, purge_deleted_meta,
                      signed_status, src_import, structure_fields)
from .write_common import router, _normalize_tags, _normalize_anomer
from .collection_lock import guard_collection_unlocked
from . import audit


class SampleIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str
    name_en: str | None = None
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
    # GB 30000 中国 GHS / 危化品目录 / GB/T 37885-2019（2026-12-29）
    ghs_signal: str | None = None
    ghs_codes: str | None = None
    hazard_list_no: str | None = None
    category_code: str | None = None
    location_path: str | None = None
    ich_solvent_class: str | None = None
    gmp_starting_material: int | None = None


class SamplePatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str | None = None
    name_en: str | None = None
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
    # GB 30000 中国 GHS / 危化品目录 / GB/T 37885-2019（2026-12-29）
    ghs_signal: str | None = None
    ghs_codes: str | None = None
    hazard_list_no: str | None = None
    category_code: str | None = None
    location_path: str | None = None
    ich_solvent_class: str | None = None
    gmp_starting_material: int | None = None


def _normalize_standards(fields: dict, existing_roles: str | None = None) -> None:
    """GB 30000 / 危化品目录 / GB/T 37885 结构化字段校验（就地修改）。"""
    std = src_import("chemical_standards")
    if "ghs_signal" in fields:
        sig = (fields["ghs_signal"] or "").strip()
        if sig and sig not in std.GHS_SIGNALS:
            raise HTTPException(400, "GHS 信号词只能是「危险」或「警告」")
        fields["ghs_signal"] = sig or None
    if "ghs_codes" in fields:
        try:
            fields["ghs_codes"] = std.normalize_ghs_codes(fields["ghs_codes"]) or None
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if "hazard_list_no" in fields:
        try:
            fields["hazard_list_no"] = std.normalize_hazard_list_no(fields["hazard_list_no"]) or None
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if "category_code" in fields:
        roles_text = fields.get("roles") if "roles" in fields else existing_roles
        main = src_import("reaction_roles").split_tags(roles_text)[0] if roles_text else None
        try:
            fields["category_code"] = std.normalize_category_code(fields["category_code"], main) or None
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if "ich_solvent_class" in fields:
        try:
            fields["ich_solvent_class"] = std.normalize_ich_solvent_class(
                fields["ich_solvent_class"]) or None
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if "gmp_starting_material" in fields and fields["gmp_starting_material"] is not None:
        fields["gmp_starting_material"] = 1 if fields["gmp_starting_material"] else 0


def _check_sample_collection(st, cid) -> None:
    """药剂只能归属药剂库（kind='sample'）；两类库 id 空间重叠，防跨类误归属。"""
    if cid is None:
        return
    row = st.one("SELECT kind FROM collections WHERE id=?", (cid,))
    if row is None or row["kind"] != "sample":
        raise HTTPException(400, "所属药剂库不存在或不是药剂库")
    guard_collection_unlocked(st, cid)


@router.post("/samples")
def create_sample(p: SampleIn) -> dict:
    name = p.name.strip()
    if not name:
        raise HTTPException(400, "药剂名不能为空")
    fields = {k: v for k, v in p.model_dump().items() if v is not None}
    fields["name"] = name
    if "anomer" in fields:
        fields["anomer"] = _normalize_anomer(fields["anomer"])
    _normalize_standards(fields)
    if fields.get("molfile") and not fields.get("smiles"):
        fields["inchikey"] = inchikey_from(molfile=fields["molfile"])
    # SMILES/molfile 解析可能很慢：放在写锁外先算完，避免长时间阻塞其它写请求。
    if p.smiles:
        fields.update(structure_fields(src_import("chem"), p.smiles))
    with open_store() as (st, _):
        _check_sample_collection(st, fields.get("collection_id"))
        with st.transaction():
            sid = st.add_sample(**fields)
            audit.append(st.conn, "create", "sample", sid, f"新建药剂 {name}",
                         after={"name": name, "smiles": fields.get("smiles")})
    return {"ok": True, "id": sid}


@router.patch("/samples/{sid}")
def patch_sample(sid: int, p: SamplePatch) -> dict:
    fields = {k: v for k, v in p.model_dump(exclude_unset=True).items()}
    if "name" in fields and not (fields["name"] or "").strip():
        raise HTTPException(400, "药剂名不能为空")
    if "anomer" in fields:
        fields["anomer"] = _normalize_anomer(fields["anomer"])
    existing_roles = None
    if "category_code" in fields and "roles" not in fields:
        with open_store(write=False) as (st, _):
            row = st.one("SELECT roles FROM samples WHERE id=?", (sid,))
            if row is None:
                raise HTTPException(404, "药剂不存在")
            existing_roles = row["roles"]
    _normalize_standards(fields, existing_roles)
    if fields.get("molfile") and not fields.get("smiles"):
        fields["inchikey"] = inchikey_from(molfile=fields["molfile"])
    elif "smiles" in fields and not fields["smiles"] and "molfile" not in fields:
        fields["inchikey"] = None
    # 与新建相同：结构解析在写锁外完成；只读的别名/标签/空值清理不依赖数据库。
    if fields.get("smiles"):
        fields.update(structure_fields(src_import("chem"), fields["smiles"]))
    elif "smiles" in fields and not fields["smiles"]:
        fields.update({"smiles": "", "molfile": None, "formula": "", "mw": None})
    if "tags" in fields:
        fields["tags"] = _normalize_tags(fields["tags"] or [])
    with open_store() as (st, _):
        if st.one("SELECT id FROM samples WHERE id=?", (sid,)) is None:
            raise HTTPException(404, "药剂不存在")
        guard_unlocked(st, "sample", sid)
        if not fields:
            return {"ok": True}
        _check_sample_collection(st, fields.get("collection_id"))
        with st.transaction():
            old = dict(st.sample(sid) or {})
            st.save_snapshot("sample", sid, "save")     # 改前留一份，可一键恢复
            st.update_sample(sid, **fields)
            audit.append(st.conn, "update", "sample", sid,
                         f"修改药剂 #{sid}：{','.join(fields.keys())}",
                         before={k: old.get(k) for k in fields}, after=fields)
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
            audit.append(st.conn, "delete", "sample", sid,
                         f"删除药剂 #{sid} {name}", before={"name": name})
    return {"ok": True}


class StructureIn(BaseModel):
    source: str


@router.post("/samples/{sid}/structure")
def set_structure(sid: int, p: StructureIn) -> dict:
    """Ketcher / SMILES 回来都走这里：解析成功才落库。"""
    fields = structure_fields(src_import("chem"), p.source)
    with open_store() as (st, _):
        if st.one("SELECT id FROM samples WHERE id=?", (sid,)) is None:
            raise HTTPException(404, "药剂不存在")
        guard_unlocked(st, "sample", sid)
        with st.transaction():
            st.save_snapshot("sample", sid, "save")
            st.update_sample(sid, **fields)
            audit.append(st.conn, "update", "sample", sid, f"修改药剂 #{sid}：结构式",
                         after={"smiles": fields.get("smiles"),
                                "formula": fields.get("formula"), "mw": fields.get("mw")})
    return {"ok": True, **{k: fields[k] for k in ("smiles", "formula", "mw")}}


class SendSampleIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    target_collection_id: int


@router.post("/samples/{sid}/send")
def send_sample(sid: int, p: SendSampleIn) -> dict:
    """把一条药剂完整复制（含结构/笔记/附件）到另一个药剂库；原库保留。

    复制后是新记录，不带锁定与签名状态，可独立编辑；附件文件在磁盘上另存一份，
    避免删除任一副本时互相影响。
    """
    with open_store() as (st, _):
        src = dict(st.one("SELECT * FROM samples WHERE id=?", (sid,)) or {})
        if not src:
            raise HTTPException(404, "药剂不存在")
        target = st.one("SELECT id, kind FROM collections WHERE id=?", (p.target_collection_id,))
        if target is None or target["kind"] != "sample":
            raise HTTPException(400, "目标药剂库不存在")
        guard_collection_unlocked(st, p.target_collection_id)
        if src.get("collection_id") == p.target_collection_id:
            raise HTTPException(400, "目标库与该药剂当前所属库相同")
        with st.transaction():
            stamp = src_import("store_schema").now()
            new_row = dict(src)
            for k in ("id", "created", "updated", "locked", "locked_at"):
                new_row.pop(k, None)
            # 副本是新记录：创建/更新时间必须重新生成，否则列表/详情/日历都读不到时间。
            new_row["created"] = stamp
            new_row["updated"] = stamp
            new_row["collection_id"] = p.target_collection_id
            cols = ", ".join(new_row)
            marks = ",".join("?" for _ in new_row)
            cur = st.conn.execute(f"INSERT INTO samples({cols}) VALUES ({marks})",
                                  tuple(new_row.values()))
            new_id = cur.lastrowid
            # 复制绘图与笔记块
            for table in ("drawings", "blocks"):
                rows = st.q(f"SELECT * FROM {table} WHERE owner_type='sample' AND owner_id=?", (sid,))
                for r in rows:
                    d = dict(r)
                    d.pop("id", None)
                    d["owner_id"] = new_id
                    d["created"] = stamp
                    d["updated"] = stamp
                    cs = ", ".join(d)
                    ms = ",".join("?" for _ in d)
                    st.conn.execute(f"INSERT INTO {table}({cs}) VALUES ({ms})", tuple(d.values()))
            # 复制附件并另存文件；任何一步失败都清理已复制文件并回滚事务
            atts = st.q("SELECT * FROM attachments WHERE owner_type='sample' AND owner_id=?", (sid,))
            copied_files: list[str] = []
            try:
                for a in atts:
                    d = dict(a)
                    src_path = st.resolve_attachment_path(d.get("path"))
                    new_rel = ""
                    if src_path and os.path.isfile(src_path):
                        ext = os.path.splitext(src_path)[1]
                        new_rel = f"sample/{new_id}/{uuid.uuid4().hex}{ext}"
                        dst = os.path.join(st.attach_dir, new_rel.replace("/", os.sep))
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        shutil.copy2(src_path, dst)
                        copied_files.append(dst)
                    d.pop("id", None)
                    d["owner_id"] = new_id
                    d["path"] = new_rel or d.get("path")
                    cs = ", ".join(d)
                    ms = ",".join("?" for _ in d)
                    st.conn.execute(f"INSERT INTO attachments({cs}) VALUES ({ms})", tuple(d.values()))
            except Exception:
                for dst in copied_files:
                    try:
                        os.remove(dst)
                    except OSError:
                        pass
                raise
            audit.append(st.conn, "send", "sample", new_id,
                         f"复制药剂 #{sid} {src.get('name')} 到药剂库 #{p.target_collection_id}",
                         before={"source_id": sid, "collection_id": src.get("collection_id")},
                         after={"new_id": new_id, "collection_id": p.target_collection_id})
    return {"ok": True, "id": new_id, "source_id": sid,
            "target_collection_id": p.target_collection_id}


# ---------------------------------------------------------------- 反应
