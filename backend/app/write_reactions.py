# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

import os
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from .service import guard_unlocked, open_store, purge_deleted_meta
from .write_common import router, _normalize_tags


class ReactionIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    title: str
    code: str | None = None
    collection_id: int | None = None
    conditions: str | None = None
    procedure: str | None = None
    yield_pct: float | None = None
    note: str | None = None


class ReactionPatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    title: str | None = None
    code: str | None = None
    collection_id: int | None = None
    conditions: str | None = None
    procedure: str | None = None
    yield_pct: float | None = None
    note: str | None = None
    tags: list[dict] | None = None


@router.post("/reactions")
def create_reaction(p: ReactionIn) -> dict:
    title = p.title.strip()
    if not title:
        raise HTTPException(400, "反应标题不能为空")
    fields = {k: v for k, v in p.model_dump().items() if v is not None}
    fields["title"] = title
    with open_store() as (st, _):
        rid = st.add_reaction(**fields)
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
        with st.transaction():
            st.save_snapshot("reaction", rid, "save")
            st.update_reaction(rid, **fields)
    return {"ok": True}


@router.delete("/reactions/{rid}")
def remove_reaction(rid: int) -> dict:
    with open_store() as (st, _):
        guard_unlocked(st, "reaction", rid)
        with st.transaction():
            st.delete_reaction(rid)
            purge_deleted_meta(st, "reaction", rid)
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
            new_code = _next_branch_code(st, src["code"])
            # 只复制内容字段；不复制 locked / locked_at / 时间戳 / 产率（新实验未做）
            fields = {
                "code": new_code,
                "title": src["title"],
                "procedure": src["procedure"],
                "conditions": src["conditions"],
                "note": src["note"],
                "collection_id": src["collection_id"],
            }
            new_id = st.add_reaction(**fields)

            # 组分（保留当量/用量/单位/手写名/手动分子量与关联样品）
            comp_cols = ("sample_id", "role", "equivalents", "amount", "unit",
                         "label", "actual", "mw", "source")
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
    return {"ok": True, "id": new_id, "code": new_code,
            "components": n_comp, "drawings": n_draw, "blocks": n_blk}
