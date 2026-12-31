# -*- coding: utf-8 -*-
"""由 write_api.py 按资源拆分，共用 write_common.router。"""
from __future__ import annotations

from collections import Counter
import math
import threading
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from .chemview import _chem
from .service import guard_unlocked, open_store, require_owner
from . import audit
from .write_common import router


from .service import src_import as _src_import
_roles = _src_import("reaction_roles")


class ComponentIn(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    role: str = "反应物"
    functions: list[str] | None = None
    mw: float | None = None
    sample_id: int | None = None
    label: str | None = None
    equivalents: float | None = None
    amount: float | None = None
    unit: str | None = None
    actual: float | None = None
    is_desired_product: int | None = None
    impurity_class: str | None = None


class ComponentPatch(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    role: str | None = None
    functions: list[str] | None = None
    mw: float | None = None
    sample_id: int | None = None
    label: str | None = None
    equivalents: float | None = None
    amount: float | None = None
    unit: str | None = None
    actual: float | None = None
    is_desired_product: int | None = None
    impurity_class: str | None = None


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
            # 反应式空槽占位（如中间试剂槽的 *）不建组分
            if mol.GetNumAtoms() == 0 or all(a.GetAtomicNum() == 0 for a in mol.GetAtoms()):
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
                "SELECT c.id, c.role, c.label, c.ref_code, c.source, c.sample_id, c.mw, "
                "s.smiles AS s_smiles, s.molfile AS s_molfile "
                "FROM reaction_components c LEFT JOIN samples s ON s.id=c.sample_id "
                "WHERE c.reaction_id=? ORDER BY c.id", (rid,))
            manual_counts: Counter = Counter()
            manual_mw_pool: list[dict] = []
            plain_pool: list[dict] = []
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
                else:
                    # 手动行没有关联样品、label 也不是 SMILES（例如手填「7-62」），
                    # 记下角色+分子量，供下面按 MW 去重，避免编辑反应式后重复建组分。
                    try:
                        mw = float(r["mw"]) if r["mw"] not in (None, "") else None
                    except (TypeError, ValueError):
                        mw = None
                    manual_mw_pool.append({"id": r["id"], "role": r["role"], "mw": mw})
                    # 既没有结构也没有摩尔质量的纯文本手填行（如「7-48」）：
                    # 记下来，供下面按同角色数量一致时有序回填，避免重复生成。
                    if (r["sample_id"] is None and mw is None and r["label"]
                            and not r["ref_code"]):
                        plain_pool.append({"id": r["id"], "role": r["role"],
                                           "label": r["label"]})

            # 按分子量把手动行匹配到反应式里的结构；仅当同角色下该 MW 对应唯一结构时启用，
            # 防止同分异构体被误判成同一组分。每条手动行最多匹配一次。
            mw_groups: dict[tuple[str, float], set[str]] = {}
            for (role, canon), mw in mw_by_key.items():
                mw_groups.setdefault((role, round(float(mw), 2)), set()).add(canon)
            consumed: set[int] = set()
            for key, wanted in desired.items():
                if manual_counts.get(key, 0) >= wanted:
                    continue
                role, _canon = key
                target = float(mw_by_key[key])
                if len(mw_groups.get((role, round(target, 2)), set())) > 1:
                    continue
                for mr in manual_mw_pool:
                    if manual_counts.get(key, 0) >= wanted:
                        break
                    if (mr["id"] in consumed or mr["role"] != role
                            or mr["mw"] is None or abs(mr["mw"] - target) > 0.002):
                        continue
                    consumed.add(mr["id"])
                    manual_counts[key] += 1

            # 2026-12-30：没填摩尔质量也没关联结构的纯文本手填行（7-48 / 7-49），
            # 上述按 MW 匹配必然落空。若同角色「手填行数 == 反应式尚未匹配的结构数」，
            # 按列表顺序一一绑定：把 SMILES/MW 回填到手填行，原编号存进 ref_code，
            # 之后同步即可按结构识别这些行，不再重复建 source='scheme' 组分。
            # 数量不等时不猜测，返回提示让用户补摩尔质量或关联药剂。
            matched_by_order: list[dict] = []
            deficits: dict[str, list[tuple[str, float]]] = {}
            for (role, canon), wanted in desired.items():
                # 已存在的 scheme 自动行已经占了结构位，计算“还缺多少”时先扣除；
                # 否则先同步过反应式、后加手填行再改反应式时，手填行永远对不上，
                # 会重复建一条 scheme 行（2026-12-30 复审 R6）。
                covered = len(scheme_rows.get((role, canon), []))
                gap = wanted - manual_counts.get((role, canon), 0) - covered
                for _ in range(max(0, gap)):
                    deficits.setdefault(role, []).append((canon, float(mw_by_key[(role, canon)])))
            plains_by_role: dict[str, list[dict]] = {}
            for mr in plain_pool:
                if mr["id"] not in consumed:
                    plains_by_role.setdefault(mr["role"], []).append(mr)
            unbound_plain = 0
            for role, plain in plains_by_role.items():
                structs = deficits.get(role, [])
                if plain and structs and len(plain) == len(structs):
                    for mr, (canon, mw) in zip(plain, structs):
                        st.run(
                            "UPDATE reaction_components SET label=?, mw=?, ref_code=? WHERE id=?",
                            (canon, mw, mr["label"], mr["id"]))
                        manual_counts[(role, canon)] += 1
                        matched_by_order.append({"id": mr["id"], "role": role,
                                                 "ref_code": mr["label"],
                                                 "label": canon, "mw": mw})
                else:
                    unbound_plain += len(plain)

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
            if added or removed or matched_by_order:
                audit.append(st.conn, "update", "reaction", rid,
                             f"从反应式同步组分：+{len(added)} / -{removed}"
                             f" / 按序对应 {len(matched_by_order)}",
                             after={"added": len(added), "removed": removed,
                                    "matched_by_order": matched_by_order})
    out = {"ok": True, "added": len(added), "removed": removed,
           "items": added, "invalid": invalid,
           "matched_by_order": matched_by_order}
    warns: list[str] = []
    if invalid:
        warns.append("无法解析的片段：" + "、".join(invalid))
    if unbound_plain:
        warns.append(f"有 {unbound_plain} 条手填组分缺少摩尔质量/结构且数量与反应式不一致，"
                     "未自动对应；请补填摩尔质量或关联药剂后重新同步")
    if warns:
        out["warnings"] = warns
    return out


def _norm_fields(data: dict, partial: bool = False) -> dict:
    """校验角色并规范化功能标签为逗号分隔字符串。"""
    if "role" in data and data["role"] not in _roles.ALL_ROLES:
        raise HTTPException(400, f"未知的角色：{data['role']}")
    if "functions" in data:
        funcs = _roles.join_tags(data.pop("functions") or [])
        data["functions"] = funcs or None
    if "impurity_class" in data:
        try:
            data["impurity_class"] = _src_import(
                "chemical_standards").normalize_ich_impurity_class(data["impurity_class"]) or None
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    if "is_desired_product" in data and data["is_desired_product"] is not None:
        data["is_desired_product"] = 1 if data["is_desired_product"] else 0
    if partial:
        return data
    if data.get("is_desired_product") is None:
        data["is_desired_product"] = 1 if data.get("role") == "产物" else 0
    return {k: v for k, v in data.items() if v is not None}


def _component_actual_target(row: dict | None) -> tuple[int | None, float]:
    """组分对应的库存扣减目标：(sample_id, actual 克数)；无关联/无 actual 为 (None, 0)。"""
    if not row:
        return None, 0.0
    sid = row.get("sample_id")
    try:
        amount = float(row.get("actual")) if row.get("actual") is not None else 0.0
    except (TypeError, ValueError):
        return None, 0.0
    if sid is None or not math.isfinite(amount) or amount <= 0:
        return None, 0.0
    return sid, amount


def _deduct_key(cid: int, sample_id: int) -> str:
    # 样品 id 必须进 key：否则把组分改关联到另一药剂时还会沿用旧样品的累计扣减
    return f"component:{cid}:sample:{sample_id}"


def _sync_component_inventory(st, rid: int, cid: int,
                              old_row: dict | None, new_row: dict | None) -> None:
    """把组分的 actual 目标消耗同步到库存（必须在调用方事务内）。

    - 同一样品：按目标值调整差额（actual 清空/置 0 → 目标 0，回补此前扣减）
    - 改关联药剂：旧样品目标归 0 冲销，新样品按新 actual 重新计
    - 删除组分：old_row 有值、new_row=None → 目标 0 冲销
    会改样品存量前先做定稿/签名保护（锁定样品不能被联动改写）。
    """
    old_sid, old_amt = _component_actual_target(old_row)
    new_sid, new_amt = _component_actual_target(new_row)
    if old_sid == new_sid and abs(old_amt - new_amt) <= 1e-9:
        return
    inv = _src_import("inventory")
    if old_sid == new_sid:
        # old_sid 与 new_sid 同为 None 时上面已返回；这里必然有 sample
        guard_unlocked(st, "sample", old_sid)
        inv.consume(st, old_sid, new_amt, "g", reaction_id=rid, component_id=cid,
                    deduct_key=_deduct_key(cid, old_sid), note="反应组分实际投料")
        return
    if old_sid is not None and old_amt > 0:
        guard_unlocked(st, "sample", old_sid)
        inv.consume(st, old_sid, 0, "g", reaction_id=rid, component_id=cid,
                    deduct_key=_deduct_key(cid, old_sid), note="组分更换/清空·冲销")
    if new_sid is not None:
        guard_unlocked(st, "sample", new_sid)
        inv.consume(st, new_sid, new_amt, "g", reaction_id=rid, component_id=cid,
                    deduct_key=_deduct_key(cid, new_sid), note="反应组分实际投料")


@router.post("/reactions/{rid}/components")
def add_component(rid: int, p: ComponentIn) -> dict:
    fields = _norm_fields(p.model_dump())
    fields.setdefault("role", "反应物")
    with open_store() as (st, _):
        require_owner(st, "reaction", rid)
        guard_unlocked(st, "reaction", rid)
        with st.transaction():
            st.save_snapshot("reaction", rid, "save")
            cid = st.add_component(rid, **fields)
            _sync_component_inventory(st, rid, cid, None, fields)
            audit.append(st.conn, "create", "component", cid,
                         f"反应 #{rid} 新增组分（{fields.get('role')}）", after=fields)
    return {"ok": True, "id": cid}


@router.patch("/components/{cid}")
def patch_component(cid: int, p: ComponentPatch) -> dict:
    fields = _norm_fields(p.model_dump(exclude_unset=True), partial=True)
    with open_store() as (st, _):
        row = st.one("SELECT reaction_id FROM reaction_components WHERE id=?", (cid,))
        if row is None:
            raise HTTPException(404, "组分不存在")
        guard_unlocked(st, "reaction", row["reaction_id"])
        if fields:
            # 用户手动改过的自动组分转为手动组分，之后不再被反应式同步清理
            fields["source"] = None
            with st.transaction():
                st.save_snapshot("reaction", row["reaction_id"], "save")
                old = dict(st.one("SELECT * FROM reaction_components WHERE id=?", (cid,)) or {})
                st.update_component(cid, **fields)
                now_row = dict(st.one("SELECT * FROM reaction_components WHERE id=?", (cid,)) or {})
                _sync_component_inventory(st, row["reaction_id"], cid, old, now_row)
                audit.append(st.conn, "update", "component", cid,
                             f"修改组分 #{cid}（{','.join(fields.keys())}）",
                             before={k: old.get(k) for k in fields} if old else None,
                             after=fields)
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
            old = dict(st.one("SELECT * FROM reaction_components WHERE id=?", (cid,)) or {})
            _sync_component_inventory(st, row["reaction_id"], cid, old, None)
            st.delete_component(cid)
            audit.append(st.conn, "delete", "component", cid,
                         f"删除组分 #{cid}", before=old)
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
