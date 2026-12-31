# -*- coding: utf-8 -*-
"""反应组成双向实时计算引擎（纯函数，不依赖 GUI，可单独自检）。

核心思路：
- 摩尔量：质量单位按 g 换算（mg/kg 自动折算），配合分子量算 mmol；
  直接写 mmol / mol 的行按摩尔数入账。
- 双向之一（改用量）：被改的行成为「基准」——其它行里
  · 当量已填、有分子量的 → 反推所需用量（计划投料量）；
  · 当量没填但用量已填的 → 逆算出它相对基准的实际当量。
  基准自己当量为空时补成 1.0（限量试剂惯例）。
- 双向之二（改当量）：按基准的摩尔量 × 该行当量，直接算该行所需用量。
- 溶剂不参与化学计量（一般过量、不按当量算），只在它自己被编辑时动。
- 限量试剂：反应物/试剂里「摩尔量 ÷ 当量」最小者。
- 理论产量：限量试剂摩尔量 × 产物当量 × 产物分子量。
- 实际产率：产物行填了实测称量（克）→ 实测摩尔 ÷ 理论摩尔 × 100%。

「用量」列是计划投料量，可以被双向计算改写；实际称了多少填「实测」列，
两者分开，不会互相覆盖。
"""
from __future__ import annotations

import math
import re

import reaction_roles as roles

# 角色：参与化学计量的行（起始物料/反应物/试剂/催化剂 + 产物/中间体/副产物）
REACTIVE_ROLES = roles.REACTIVE_ROLES

MASS_UNITS = {"g": 1.0, "克": 1.0, "mg": 0.001, "毫克": 0.001,
              "kg": 1000.0, "千克": 1000.0, "公斤": 1000.0}
MOL_UNITS = {"mmol": 1.0, "mol": 1000.0}


def _unit(text):
    return (text or "g").strip().lower() or "g"


def _asdict(c):
    """sqlite3.Row 和 dict 都接受。"""
    return dict(c) if not isinstance(c, dict) else c


_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _float(v):
    """把字段值转成 float。

    库里 REAL 列可能存着「5.0 g」「≥98%」这类文本：先整体转，转不了就取
    开头那段数字；实在没有数字才当缺失。
    """
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        pass
    m = _NUM_RE.search(str(v))
    return float(m.group()) if m else None


def to_g(amount, unit):
    """把数值折成克；不是质量单位返回 None。"""
    amount = _float(amount)
    if amount is None:
        return None
    f = MASS_UNITS.get(_unit(unit))
    return amount * f if f else None


def from_g(grams, unit):
    """把克数折回目标单位；不是质量单位返回 None。"""
    if grams is None:
        return None
    f = MASS_UNITS.get(_unit(unit))
    return grams / f if f else None


def effective_mw(c):
    """这一行的有效摩尔质量：手动填的 mw 优先，其次关联药剂的 s_mw。"""
    c = _asdict(c)
    manual = _float(c.get("mw"))
    if manual:
        return manual
    return _float(c.get("s_mw"))


def row_mmol(c):
    """这一行的摩尔量（mmol）。算不出返回 None。

    需要三者有二：用量 + 单位 +（质量单位时的）分子量。
    """
    c = _asdict(c)
    amt = _float(c.get("amount"))
    if amt is None:
        return None
    u = _unit(c.get("unit"))
    if u in MOL_UNITS:
        return amt * MOL_UNITS[u]
    mw = effective_mw(c)
    g = to_g(amt, u)
    if g is None or not mw:
        return None
    return g / mw * 1000.0


def eff_eq(c):
    """有效当量：没填按 1.0（溶剂除外——溶剂没有化学计量意义）。"""
    c = _asdict(c)
    eq = _float(c.get("equivalents"))
    if eq is not None:
        return eq
    return None if c.get("role") in roles.NON_STOICH_ROLES else 1.0


def amount_for_mmol(mmol, unit, mw):
    """把目标摩尔量写成该行单位下的数值；写不出来返回 None。"""
    u = _unit(unit)
    mw = _float(mw)
    if u in MOL_UNITS:
        return mmol / MOL_UNITS[u]
    if not mw:
        return None
    g = mw / 1000.0 if mmol is None else mmol * mw / 1000.0
    return from_g(g, u)


def _fmt(x, nd=2):
    if x is None:
        return None
    try:
        x = round(float(x), nd)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(x):
        return None
    try:
        return int(x) if x == int(x) else x
    except (OverflowError, ValueError):
        return x


def recalc(rows, edited_cid, mode):
    """双向重算。

    rows      : store.components(rid) 的行（list[dict-like]，能 .get）
    edited_cid: 刚被编辑的组成 id
    mode      : "amount"（改了用量）| "equiv"（改了当量）

    返回 (updates, note)：
      updates: [(cid, {字段: 值}), ...]  —— 需要写库的改动，不含没有变化的行
      note   : 一句话说明，出错时给原因（空串 = 正常）
    """
    rows = [dict(r) for r in rows]
    edited = next((r for r in rows if r["id"] == edited_cid), None)
    if edited is None:
        return [], "找不到被编辑的行"

    updates = []
    mmol_a = None

    if mode == "amount":
        mmol_a = row_mmol(edited)
        if mmol_a is None:
            return [], ("基准行算不出摩尔量：需要用量（g/mg/mmol）"
                        "和分子量（关联样品才有）。")
        if _float(edited.get("equivalents")) is None:
            updates.append((edited_cid, {"equivalents": 1.0}))
            edited["equivalents"] = 1.0
        a_eq = eff_eq(edited)
        for r in rows:
            if r["id"] == edited_cid or r.get("role") in roles.NON_STOICH_ROLES:
                continue
            mw = effective_mw(r)
            eq = _float(r.get("equivalents"))
            if eq is not None:
                # 有当量 → 反推所需用量
                if mw is None:
                    continue
                need = mmol_a * eq / a_eq
                amt = amount_for_mmol(need, r.get("unit"), mw)
                if amt is not None:
                    updates.append((r["id"], {"amount": _fmt(amt)}))
            else:
                # 没当量但有用量 → 逆算当量
                mmol_r = row_mmol(r)
                if mmol_r is not None:
                    updates.append((r["id"],
                                    {"equivalents": _fmt(mmol_r / mmol_a, 2)}))
    elif mode == "equiv":
        # 基准 = 第一条能算出摩尔量的起始物料/反应物/试剂（退而求其次任何行）
        base = None
        for want in roles.BASE_ROLES:
            base = next((r for r in rows
                         if r["id"] != edited_cid
                         and r.get("role") == want
                         and row_mmol(r) is not None), None)
            if base:
                break
        if base is None:
            base = next((r for r in rows
                         if r["id"] != edited_cid and row_mmol(r) is not None),
                        None)
        if base is None:
            return [], "先给一条反应物填上用量（要有关联样品的分子量），才能按当量算其它行。"
        mmol_a = row_mmol(base)
        a_eq = eff_eq(base)
        mw = effective_mw(edited)
        if edited.get("role") in roles.NON_STOICH_ROLES:
            return [], f"{edited.get('role') or '该角色'}不按当量算，请直接填用量。"
        if not mw:
            return [], "这一行没有分子量（要关联样品），算不出所需用量。"
        eq_x = _float(edited.get("equivalents"))
        if eq_x is None:
            return [], "当量为空，没什么可算的。"
        need = mmol_a * eq_x / (a_eq if a_eq else 1.0)
        amt = amount_for_mmol(need, edited.get("unit"), mw)
        if amt is None:
            return [], "单位不是 g/mg/mmol，算不出用量。"
        updates.append((edited_cid, {"amount": _fmt(amt)}))
    else:
        return [], "未知模式"

    return updates, ""


def limiting_row(rows):
    """限量试剂：反应物/试剂里 摩尔量÷有效当量 最小者。"""
    rows = [_asdict(r) for r in rows]
    best, best_v = None, None
    for r in rows:
        if r.get("role") not in roles.LIMITING_ROLES:
            continue
        mmol = row_mmol(r)
        if mmol is None:
            continue
        eq = eff_eq(r)
        v = mmol / eq if eq else mmol
        if best_v is None or v < best_v:
            best, best_v = r, v
    return best


def yield_report(rows):
    """理论产量与实际产率。

    返回 dict：
      base      基准行（第一条能算摩尔量的反应物/试剂）
      base_mmol 基准摩尔量
      limiting  限量试剂行（可能为 None）
      items     [{row, theo_mmol, theo_g, actual_g, pct}] 只含算得动的产物
      pct       汇总产率（产物都有实测且都算得动时取第一个产物；否则 None）
    """
    rows = [dict(r) for r in rows]
    base = None
    for want in roles.BASE_ROLES:
        base = next((r for r in rows
                     if r.get("role") == want and row_mmol(r) is not None), None)
        if base:
            break
    if base is None:
        base = next((r for r in rows if row_mmol(r) is not None), None)
    lim = limiting_row(rows)
    lim_mmol = None
    if lim is not None:
        lim_raw = row_mmol(lim)
        lim_eq = eff_eq(lim)
        # limiting_row 比较的是「实际摩尔量 ÷ 有效当量」；理论产量必须用这个
        # 折合后的限量基准，而不是限量试剂的实际摩尔量。例：POCl3 5 当量、
        # 实际 1.49 mmol 时，折合基准仍是 0.30 mmol，不能拿 1.49 mmol 去乘
        # 产物分子量（会把理论产量算成约 3 倍以上）。
        if lim_raw is not None:
            lim_mmol = lim_raw / lim_eq if lim_eq else lim_raw
    items = []
    for r in rows:
        if r.get("role") != "产物":
            continue
        mw = effective_mw(r)
        eq = eff_eq(r)
        if not mw or not lim_mmol:
            continue
        theo_mmol = lim_mmol * (eq if eq else 1.0)
        theo_g = theo_mmol * mw / 1000.0
        actual_g = _float(r.get("actual"))
        pct = (actual_g / mw * 1000.0 / theo_mmol * 100.0
               if actual_g is not None and actual_g >= 0 else None)
        items.append({"row": r, "theo_mmol": theo_mmol, "theo_g": theo_g,
                      "actual_g": actual_g, "pct": pct})
    pct = None
    if items:
        pcts = [it["pct"] for it in items if it["pct"] is not None]
        if pcts:
            pct = pcts[0]
    return {"base": base, "base_mmol": row_mmol(base) if base else None,
            "limiting": lim, "items": items, "pct": pct}


def actual_to_g(text):
    """把实测输入折成克存储；解析不了返回 None。

    只认质量单位（g/mg/kg），写 mL 这类体积单位会让调用方提示。
    返回 (grams, unit_display, err)；grams None 且 err 空 = 空输入。
    """
    from gui import parse_amount  # 局部 import 避免循环
    amt, unit = parse_amount(text)
    if amt is None:
        return None, None, ("用量要带数字" if (text or "").strip() else "")
    u = _unit(unit)
    if u in MASS_UNITS:
        return amt * MASS_UNITS[u], _unit(unit), ""
    return None, unit, "实测称量只认质量单位（g / mg / kg），体积请先换算成质量。"


def summary_text(rows, rep=None):
    """组成表下面那行汇总。"""
    rep = rep or yield_report(rows)
    parts = []
    base, mmol = rep.get("base"), rep.get("base_mmol")
    if base is not None and mmol is not None:
        name = base.get("s_name") or base.get("label") or "基准"
        parts.append(f"基准 {name} {_fmt(mmol, 2)} mmol")
    lim = rep.get("limiting")
    if lim is not None:
        name = lim.get("s_name") or lim.get("label") or "限量"
        parts.append(f"限量 {name}")
    for it in rep.get("items", []):
        r = it["row"]
        name = r.get("s_name") or r.get("label") or "产物"
        seg = f"理论 {name} {it['theo_g']:.2f} g"
        if it["pct"] is not None:
            seg += f" · 实测 {it['actual_g']:g} g → {it['pct']:.0f}%"
        parts.append(seg)
    return "　·　".join(parts)


def yield_from_mass(rows, mass_g, product_mw, base_eq=1.0):
    """按「当量=base_eq 的基准行」算收率（产率）。

    rows       : 组成行（list[dict]，能 .get）
    mass_g     : 收率行输入的产物实际质量（克）
    product_mw : 收率行手填的产物摩尔质量
    base_eq    : 基准行的当量（默认 1.0）

    返回 dict：{ok, base_mmol, theo_g, pct, note}
      base_mmol 基准行摩尔量；theo_g 理论产量；pct 收率（%）
    """
    rows = [dict(r) for r in rows]
    mw = _float(product_mw)
    mass = _float(mass_g)
    if mw is None or not math.isfinite(mw) or mw <= 0:
        return {"ok": False, "note": "先填产物摩尔质量"}
    if mass is None or not math.isfinite(mass) or mass < 0:
        return {"ok": False, "note": "先填产物质量（克）"}
    eq = _float(base_eq)
    if eq is None or not math.isfinite(eq) or eq <= 0:
        return {"ok": False, "note": "基准当量必须大于 0"}

    # 基准：优先起始物料/反应物/试剂里当量 == base_eq 且能算出摩尔量的行
    base = None
    for want in roles.BASE_ROLES:
        base = next((r for r in rows
                     if r.get("role") == want
                     and _float(r.get("equivalents")) == eq
                     and row_mmol(r) is not None), None)
        if base:
            break
    if base is None:
        return {"ok": False, "note": "没有当量为 1 且能算摩尔量的反应物/试剂（需填用量+分子量）"}
    base_mmol = row_mmol(base)
    if base_mmol is None or not math.isfinite(base_mmol):
        return {"ok": False, "note": "基准行摩尔量无效，请检查用量/分子量"}
    # 收率按当量 1 的产物计：理论摩尔 = 基准摩尔 ÷ 基准行当量。
    # 默认 base_eq=1 时与原公式一致；显式传入其它当量值时避免多算。
    theo_mmol = base_mmol / eq
    theo_g = theo_mmol * mw / 1000.0
    if not math.isfinite(theo_mmol) or not math.isfinite(theo_g):
        return {"ok": False, "note": "数值超出可计算范围，请检查用量、分子量或当量"}
    pct = (mass / theo_g * 100.0) if theo_g else None
    if pct is not None and not math.isfinite(pct):
        return {"ok": False, "note": "收率数值超出范围，请检查用量/分子量/当量"}
    name = base.get("s_name") or base.get("label") or "基准"
    return {"ok": True, "base_mmol": _fmt(base_mmol, 2), "theo_g": _fmt(theo_g, 3),
            "pct": _fmt(pct, 1),
            "note": f"基准 {name} {_fmt(base_mmol, 2)} mmol · 理论 {_fmt(theo_g, 2)} g"}
