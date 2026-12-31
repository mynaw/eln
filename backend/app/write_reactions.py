# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

import os
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from .service import guard_unlocked, open_store, purge_deleted_meta
from . import audit
from .service import src_import
from .write_common import router, _normalize_tags
from .collection_lock import guard_collection_unlocked


def _check_reaction_collection(st, cid) -> None:
    """反应只能归属反应库（kind='reaction'）；两类库 id 空间重叠，防跨类误归属。"""
    if cid is None:
        return
    row = st.one("SELECT kind FROM collections WHERE id=?", (cid,))
    if row is None or row["kind"] != "reaction":
        raise HTTPException(400, "所属反应库不存在或不是反应库")
    guard_collection_unlocked(st, cid)


def _normalize_reaction_standards(fields: dict) -> None:
    if "reaction_type_class" in fields:
        try:
            fields["reaction_type_class"] = src_import(
                "chemical_standards").normalize_rxno_class(fields["reaction_type_class"]) or None
        except ValueError as exc:
            raise HTTPException(400, str(exc))


class ReactionIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    title: str
    code: str | None = None
    collection_id: int | None = None
    conditions: str | None = None
    procedure: str | None = None
    yield_pct: float | None = None
    note: str | None = None
    # ORD 结构化分区 + RXNO 反应类型（2026-12-29）
    setup: str | None = None
    workups: str | None = None
    outcomes: str | None = None
    reaction_type_class: str | None = None
    reaction_type: str | None = None


class ReactionPatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    title: str | None = None
    code: str | None = None
    collection_id: int | None = None
    conditions: str | None = None
    procedure: str | None = None
    yield_pct: float | None = None
    note: str | None = None
    setup: str | None = None
    workups: str | None = None
    outcomes: str | None = None
    reaction_type_class: str | None = None
    reaction_type: str | None = None
    tags: list[dict] | None = None


@router.post("/reactions")
def create_reaction(p: ReactionIn) -> dict:
    title = p.title.strip()
    if not title:
        raise HTTPException(400, "反应标题不能为空")
    fields = {k: v for k, v in p.model_dump().items() if v is not None}
    fields["title"] = title
    _normalize_reaction_standards(fields)
    with open_store() as (st, _):
        _check_reaction_collection(st, fields.get("collection_id"))
        with st.transaction():
            rid = st.add_reaction(**fields)
            audit.append(st.conn, "create", "reaction", rid, f"新建反应 {title}",
                         after={"title": title, "collection_id": fields.get("collection_id")})
    return {"ok": True, "id": rid}


@router.patch("/reactions/{rid}")
def patch_reaction(rid: int, p: ReactionPatch) -> dict:
    with open_store() as (st, _):
        if st.reaction(rid) is None:
            raise HTTPException(404, "反应不存在")
        guard_unlocked(st, "reaction", rid)
        fields = {k: v for k, v in p.model_dump(exclude_unset=True).items()}
        if not fields:
            return {"ok": True}
        if "title" in fields and not (fields["title"] or "").strip():
            raise HTTPException(400, "反应标题不能为空")
        if "tags" in fields:
            fields["tags"] = _normalize_tags(fields["tags"] or [])
        _normalize_reaction_standards(fields)
        _check_reaction_collection(st, fields.get("collection_id"))
        with st.transaction():
            old = dict(st.reaction(rid) or {})
            st.save_snapshot("reaction", rid, "save")
            st.update_reaction(rid, **fields)
            audit.append(st.conn, "update", "reaction", rid,
                         f"修改反应 #{rid}：{','.join(fields.keys())}",
                         before={k: old.get(k) for k in fields}, after=fields)
    return {"ok": True}


@router.delete("/reactions/{rid}")
def remove_reaction(rid: int) -> dict:
    with open_store() as (st, _):
        guard_unlocked(st, "reaction", rid)
        old = dict(st.reaction(rid) or {})
        with st.transaction():
            st.delete_reaction(rid)
            purge_deleted_meta(st, "reaction", rid)
            audit.append(st.conn, "delete", "reaction", rid,
                         f"删除反应 #{rid} {old.get('title') or ''}",
                         before={"title": old.get("title")})
    return {"ok": True}


def _next_branch_code(st, code: str | None) -> str:
    """在当前编号后追加 -N（N 从 2 起，取最小可用；删过的编号会复用）。

    7-56    → 7-56-2 / 7-56-3 …
    7-52-2-3 → 7-52-2-3-2（在当前编号后继续追加，不回退主干）
    """
    base = (code or "").strip() or "未编号"
    used = {str(r["code"]).strip() for r in st.reactions() if r["code"]}
    n = 2
    while f"{base}-{n}" in used:
        n += 1
    return f"{base}-{n}"


@router.post("/reactions/{rid}/branch")
def branch_reaction(rid: int) -> dict:
    """复制当前反应为新分支（含组分/绘图/笔记/附件），自动编号主干-N。"""
    with open_store() as (st, _):
        with st.transaction():
            src = st.reaction(rid)
            if src is None:
                raise HTTPException(404, "反应不存在")
            # 分支会在同一库新增一条未锁定记录；锁定库/继承锁定的存量子库必须先解锁。
            guard_collection_unlocked(st, src["collection_id"])
            new_code = _next_branch_code(st, src["code"])
            # 只复制内容字段；不复制 locked / locked_at / 时间戳 / 产率（新实验未做）
            fields = {
                "code": new_code,
                "title": src["title"],
                "procedure": src["procedure"],
                "conditions": src["conditions"],
                "note": src["note"],
                "collection_id": src["collection_id"],
                "setup": src["setup"] if "setup" in src.keys() else None,
                "workups": src["workups"] if "workups" in src.keys() else None,
                "outcomes": src["outcomes"] if "outcomes" in src.keys() else None,
                "reaction_type_class": src["reaction_type_class"] if "reaction_type_class" in src.keys() else None,
                "reaction_type": src["reaction_type"] if "reaction_type" in src.keys() else None,
            }
            new_id = st.add_reaction(**fields)

            # 组分（整行内容列统一取词表常量，含功能标签 / 目标产物 / 杂质分类）
            comp_cols = src_import("reaction_roles").COMPONENT_COPY_FIELDS
            for c in st.components(rid):
                kw = {k: c[k] for k in comp_cols if k in c.keys()}
                st.add_component(new_id, **kw)

            # 绘图（结构式 / Ketcher 状态都带过去）
            for d in st.drawings("reaction", rid):
                st.add_drawing(
                    "reaction", new_id, title=d["title"], kind=d["kind"],
                    data=d["data"] or "", smiles=d["smiles"] or "",
                    ket=d["ket"] or "", svg=d["svg"] or "", png=d["png"] or "",
                )

            # 笔记块（保留顺序）
            for b in st.blocks("reaction", rid):
                st.add_block("reaction", new_id, kind=b["kind"],
                             content=b["content"] or "", position=b["position"])

            # 附件：物理复制文件到新反应目录，登记新路径
            for a in st.attachments("reaction", rid):
                path = st.resolve_attachment_path(a["path"]) if a["path"] else ""
                if path and os.path.isfile(path):
                    st.import_attachment("reaction", new_id, path,
                                         kind=a["kind"] or "其他", title=a["title"])
                else:
                    st.link_attachment("reaction", new_id, a["path"] or "",
                                       kind=a["kind"] or "其他", title=a["title"])

            n_comp = len(st.components(new_id))
            n_draw = len(st.drawings("reaction", new_id))
            n_blk = len(st.blocks("reaction", new_id))
            audit.append(st.conn, "branch", "reaction", new_id,
                         f"由反应 #{rid} 另存新分支 {new_code}",
                         after={"source_id": rid, "code": new_code,
                                "components": n_comp, "drawings": n_draw, "blocks": n_blk})
    return {"ok": True, "id": new_id, "code": new_code,
            "components": n_comp, "drawings": n_draw, "blocks": n_blk}
