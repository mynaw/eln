# -*- coding: utf-8 -*-
"""集合/库写入接口。

2026-12-30：药剂库（kind='sample'）与反应库（kind='reaction'）同级互不隶属；
每类各有一个默认库（is_default=1），默认库禁止删除整库，只能删除其中的条目。
删除普通库时，其中的药剂/反应归到同类型默认库；删除任意库需输入登录密码确认。
约定：默认库仅保留「接收被删库条目收拢」这一初始职责，不可改名、不可删整库、
不锁定、不签名归档、不显示任何行操作按钮；以后新增任何库级功能默认排除默认库。

[子库功能已注释 2026-12-30，代码保留待恢复] 原说明：删除普通库时，子库上提到默认库。
"""
from __future__ import annotations

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict
from . import audit, auth, config
from .service import AttemptLimiter, open_store, signed_status
from .collection_lock import guard_collection_unlocked, is_locked_chain, subtree_ids
from .write_common import router

KINDS = ("reaction", "sample")
_DELETE_PW_LIMIT = AttemptLimiter(max_attempts=5, window=60.0)


class CollectionDeleteIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    password: str = ""


def _verify_login_password(password: str, request: Request | None = None) -> None:
    """删除任意库前二次确认当前账户的登录密码；单用户模式无登录密码则跳过。"""
    if not config.auth_on():
        return
    user = auth.current()
    if not user:
        raise HTTPException(401, "未登录")
    host = (request.client.host if request is not None and request.client else "")
    key = f"delete|{user.get('id')}|{host}"
    wait = _DELETE_PW_LIMIT.guard(key)
    if wait:
        raise HTTPException(429, f"密码尝试次数过多，请 {wait} 秒后再试")
    if not auth.verify((user.get("name") or ""), password):
        raise HTTPException(401, "登录密码错误，无法删除库")
    _DELETE_PW_LIMIT.clear(key)


def _valid_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise HTTPException(400, "库名不能为空")
    if name in (".", "..") or not name.rstrip(". "):
        raise HTTPException(400, "库名不能是 . 或 ..（会破坏导出压缩包目录）")
    return name


class CollectionIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str
    parent_id: int | None = None
    kind: str = "reaction"


class CollectionPatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str | None = None
    parent_id: int | None = None


@router.post("/collections")
def create_collection(p: CollectionIn) -> dict:
    if p.kind not in KINDS:
        raise HTTPException(400, "库类型只能是 reaction 或 sample")
    name = _valid_name(p.name)
    # [子库功能已注释 2026-12-30，代码保留待恢复] 恢复时取消下方注释
    # if p.parent_id is not None:
    #     parent = st.one("SELECT id, kind FROM collections WHERE id=?", (p.parent_id,))
    #     if parent is None or parent["kind"] != p.kind:
    #         raise HTTPException(400, "父库不存在或不属于同一类库")
    #     guard_collection_unlocked(st, p.parent_id)
    if p.parent_id is not None:
        raise HTTPException(400, "子库功能已关闭，只能新建顶层库")
    with open_store() as (st, _):
        cid = st.add_collection(name, None, p.kind)
        audit.append(st.conn, "create", "collection", cid, f"新建{p.kind}库 {name}",
                     after={"name": name, "parent_id": None, "kind": p.kind})
    return {"ok": True, "id": cid}


@router.patch("/collections/{cid}")
def patch_collection(cid: int, p: CollectionPatch) -> dict:
    with open_store() as (st, _):
        row = st.one("SELECT id, name, parent_id, kind, is_default FROM collections WHERE id=?", (cid,))
        if row is None:
            raise HTTPException(404, "库不存在")
        kind = row["kind"] or "reaction"
        guard_collection_unlocked(st, cid)
        before = {"name": row["name"]}
        new_name = _valid_name(p.name) if p.name is not None else None
        if row["is_default"] and new_name is not None and new_name != row["name"]:
            raise HTTPException(400, "默认库不能改名")
        # [子库功能已注释 2026-12-30，代码保留待恢复]
        # before = {"name": row["name"], "parent_id": row["parent_id"]}
        # # 先完成全部校验（名称 / 父库类型 / 默认库约束 / 成环），再在同一个
        # # 事务里写库；否则先把名字 commit、再校验父库失败会留下半改状态。
        # parent_set = "parent_id" in p.model_fields_set
        # if parent_set:
        #     parent = p.parent_id
        #     if parent == cid:
        #         raise HTTPException(400, "不能挂到自己下面")
        #     if parent is not None:
        #         if row["is_default"]:
        #             raise HTTPException(400, "默认库不能挂到其它库下")
        #         prow = st.one("SELECT id, kind FROM collections WHERE id=?", (parent,))
        #         if prow is None or prow["kind"] != kind:
        #             raise HTTPException(400, "父库不存在或跨类（药剂库与反应库互不隶属）")
        #         guard_collection_unlocked(st, parent)
        #     # 不能只看前 20 层：21 层以上的深链仍可能被挂成环，整棵库树从侧栏消失。
        #     seen: set[int] = set()
        #     cur = parent
        #     while cur is not None:
        #         if cur == cid:
        #             raise HTTPException(400, "不能挂到自己的子库下面")
        #         if cur in seen:
        #             break                    # 存量坏数据已有环：避免死循环
        #         seen.add(cur)
        #         above = st.one("SELECT parent_id FROM collections WHERE id=?", (cur,))
        #         cur = above["parent_id"] if above else None
        if "parent_id" in p.model_fields_set and p.parent_id is not None:
            raise HTTPException(400, "子库功能已关闭，不能设置上级库")
        with st.transaction():
            if new_name is not None:
                st.rename_collection(cid, new_name)
            # [子库功能已注释] if parent_set:
            # [子库功能已注释]     st.run("UPDATE collections SET parent_id=? WHERE id=?", (parent, cid))
            after = st.one("SELECT name FROM collections WHERE id=?", (cid,))
            audit.append(st.conn, "update", "collection", cid, f"修改库 #{cid}",
                         before=before,
                         after={"name": after["name"]} if after else None)
    return {"ok": True}


@router.delete("/collections/{cid}")
def remove_collection(cid: int, request: Request, p: CollectionDeleteIn | None = None) -> dict:
    """删普通库：需登录密码确认，条目归同类默认库；默认库禁止删除整库。"""
    _verify_login_password((p.password if p else ""), request)
    # [子库功能已注释 2026-12-30，代码保留待恢复] 原说明：条目归同类默认库、子库上提到默认库
    with open_store() as (st, _):
        old = st.one("SELECT id, name, parent_id, kind, is_default FROM collections WHERE id=?", (cid,))
        if old is None:
            return {"ok": True}
        if old["is_default"]:
            raise HTTPException(400, "默认库不能删除整库，只能删除其中的药剂或反应")
        if is_locked_chain(st, cid):
            raise HTTPException(423, "该库已锁定，请先解锁再删除")
        kind = old["kind"] or "reaction"
        # [子库功能已注释 2026-12-30，代码保留待恢复]
        # if any(is_locked_chain(st, c["id"]) for c in st.q(
        #         "SELECT id FROM collections WHERE parent_id=? AND kind=?", (cid, kind))):
        #     raise HTTPException(423, "子库已锁定，请先解锁子库再删除本库")
        table = "samples" if kind == "sample" else "reactions"
        label = "药剂" if kind == "sample" else "反应"
        # 已定稿/已签名记录不允许因为「删库」而被悄悄改归属
        blocked_records = []
        for r in st.q(f"SELECT id, {'name' if kind == 'sample' else 'title'} AS title "
                      f"FROM {table} WHERE collection_id=?", (cid,)):
            if st.is_locked(kind, r["id"]) or signed_status(st, kind, r["id"]):
                blocked_records.append(f"{label}#{r['id']} {r['title']}")
        if blocked_records:
            raise HTTPException(
                409, "库内仍有已定稿/已签名记录，请先解锁或移出后再删除：" +
                "、".join(blocked_records[:5]))
        # 子库入口已关闭，但旧库/旧备份可能仍有 parent_id 子树。删除父库时
        # 必须先把直属子库上提，避免 collections.parent_id 的 ON DELETE CASCADE
        # 把子库连同记录一起级联删除（记录 collection_id 会被 SET NULL 成孤儿）。
        blocked = set(subtree_ids(st, cid, kind))
        target = st.default_collection_id(kind)
        if target in blocked:
            alt = next((r["id"] for r in st.q(
                "SELECT id FROM collections WHERE kind=? ORDER BY id", (kind,))
                if r["id"] not in blocked), None)
            target = alt if alt is not None else st.add_collection("新建库", None, kind)
        with st.transaction():
            st.run(f"UPDATE {table} SET collection_id=? WHERE collection_id=?", (target, cid))
            # 直属子库上提到目标库；更深层的子孙仍挂在各自父库下，不受影响。
            st.run("UPDATE collections SET parent_id=? WHERE parent_id=? AND kind=?",
                   (target, cid, kind))
            st.run("DELETE FROM collections WHERE id=?", (cid,))
            audit.append(st.conn, "delete", "collection", cid,
                         f"删除{kind}库 #{cid} {old['name']}，条目归入默认库",
                         before={"name": old["name"], "kind": kind})
    return {"ok": True}
