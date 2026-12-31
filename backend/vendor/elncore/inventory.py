# -*- coding: utf-8 -*-
"""库存联动：层级库位、实际投料扣减、消耗流水与效期/低库存预警。"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

# 同维度单位换算（质量为 g，体积为 mL，计数为 个）；跨维度不自动换算
_UNITS = {
    "g": ("mass", 1.0), "kg": ("mass", 1000.0), "mg": ("mass", 0.001),
    "ug": ("mass", 1e-6), "μg": ("mass", 1e-6), "µg": ("mass", 1e-6),
    "ml": ("volume", 1.0), "l": ("volume", 1000.0),
    "ul": ("volume", 0.001), "μl": ("volume", 0.001), "µl": ("volume", 0.001),
    "个": ("count", 1.0), "支": ("count", 1.0), "瓶": ("count", 1.0),
    "pcs": ("count", 1.0), "ea": ("count", 1.0),
}
_NUM = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-zμµ个支瓶]*)\s*$")


def parse_qty(text) -> tuple[float, str, str] | None:
    """'5 g' / '500mL' / '5' → (数值, 维度, 归一化单位)。"""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text), "mass", "g"
    m = _NUM.match(str(text).strip())
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "g").lower()
    got = _UNITS.get(unit)
    if got is None:
        return None
    dim, factor = got
    return val * factor, dim, unit


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def location_parts(path: str | None) -> list[str]:
    """层级库位 '冰箱A/2层/盒03/A1' → ['冰箱A','2层','盒03','A1']。"""
    if not path:
        return []
    return [x.strip() for x in re.split(r"[/＞>]", str(path)) if x.strip()]


def consume(st, sample_id: int, amount: float, unit: str | None = None,
            reaction_id: int | None = None, component_id: int | None = None,
            deduct_key: str | None = None, note: str | None = None,
            actor: str | None = None) -> dict:
    """登记一次消耗；能同维度换算时联动扣减 samples.amount。

    deduct_key 用于组分多次编辑时的幂等：同一 key 只按「新值 − 已扣减值」调整差额。
    """
    # amount=0 只用于带 deduct_key 的“对账回补”（actual 被清空/换样品时把
    # 目标消耗降为 0）；手动登记消耗仍然必须是正数。
    if amount is None or amount < 0 or (amount == 0 and not deduct_key):
        return {"ok": False, "reason": "消耗量必须为正数"}
    row = st.one("SELECT id, name, amount, unit, stock_min FROM samples WHERE id=?", (sample_id,))
    if row is None:
        return {"ok": False, "reason": "药剂不存在"}
    q = parse_qty(f"{amount} {unit or ''}".strip())
    cur = parse_qty(f"{row['amount']} {row['unit'] or ''}".strip()) if row["amount"] is not None else None
    deducted = None
    remaining = row["amount"]
    reason = ""
    if q is None:
        reason = "消耗单位无法识别，仅登记流水"
    elif cur is None:
        reason = "药剂未设存量，仅登记流水"
    elif q[1] != cur[1]:
        reason = "消耗与存量单位维度不同（质量/体积），仅登记流水"
    else:
        stock_unit = (row["unit"] or "g").lower()
        factor = _UNITS.get(stock_unit, ("", 1.0))[1]
        target_base = q[0]                      # 本次目标累计消耗（维度基准：g / mL / 个）
        if deduct_key:
            old = st.one("SELECT COALESCE(SUM(deducted),0) d FROM stock_consumption "
                         "WHERE deduct_key=?", (deduct_key,))
            already_base = float(old["d"] or 0) * factor
            delta_base = target_base - already_base
        else:
            delta_base = target_base
        if abs(delta_base) > 1e-9:
            if delta_base > 0:
                # 不能把存量扣成负数；deducted 必须记“本次真的扣掉多少”。
                # 旧实现把 max(0, ...) 截掉的差额全额记入流水，之后把 actual
                # 调小就会按虚高的累计扣减回补（5g 库存回补成 6g）。
                actual_base = min(delta_base, max(0.0, cur[0]))
                new_base = cur[0] - actual_base
                deducted = round(actual_base / factor, 6)
                if actual_base + 1e-9 < delta_base:
                    reason = (f"库存不足，仅扣减 {deducted:g} {stock_unit}"
                              f"（目标 {amount:g}{unit or 'g'}）")
            else:
                # delta 为负：下调 actual / 清空 / 更换样品时冲销先前多扣的部分
                new_base = cur[0] - delta_base
                deducted = round(delta_base / factor, 6)
            new_amount = round(new_base / factor, 6)
            st.conn.execute("UPDATE samples SET amount=? WHERE id=?", (new_amount, sample_id))
            remaining = new_amount
        else:
            deducted = 0.0
            reason = "该组分消耗量未变化，仅跳过扣减"
    now = _now()
    cur2 = st.conn.execute(
        "INSERT INTO stock_consumption"
        "(sample_id, reaction_id, component_id, deduct_key, amount, unit, deducted, actor, note, created) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (sample_id, reaction_id, component_id, deduct_key, amount, unit, deducted,
         actor or "local", note, now))
    if not getattr(st, "_in_tx", False):
        st.conn.commit()
    return {"ok": True, "consumption_id": cur2.lastrowid, "deducted": deducted,
            "remaining": remaining, "reason": reason}


def alerts(conn, days: int = 30) -> dict:
    """返回已过期 / 临期 / 低库存 / 耗尽清单。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(samples)")}
    res: dict[str, list[dict]] = {"expiring": [], "low_stock": [], "empty": [], "expired": []}
    today = date.today()
    cutoff = today + timedelta(days=days)
    for r in conn.execute("SELECT id, name, code, amount, unit, stock_min, expiry_date "
                          "FROM samples"):
        d = dict(r)
        q = parse_qty(f"{d['amount']} {d['unit'] or ''}".strip()) if d["amount"] is not None else None
        mn = parse_qty(d["stock_min"])
        if q and q[0] <= 0:
            res["empty"].append(d)
        elif q and mn and mn[1] == q[1] and q[0] <= mn[0]:
            res["low_stock"].append(d)
        exp = (d.get("expiry_date") or "").strip()
        if exp:
            try:
                ed = date.fromisoformat(exp[:10])
                if ed < today:
                    res["expired"].append(dict(d, days_left=(ed - today).days))
                elif today <= ed <= cutoff:
                    res["expiring"].append(dict(d, days_left=(ed - today).days))
            except ValueError:
                pass
    return res
