# -*- coding: utf-8 -*-
"""极性变化分析：直接复用 22_ELN 的 polarity 模块（不重写化学口径）。

* descriptors：单结构 logP / TPSA / HBD / HBA
* compare：两结构差值 + 官能团变化 + 成因解读
* 酸碱化合物会提示以 logD(pH) 为准（22 模块原口径）
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .service import src_import

router = APIRouter(prefix="/api/polarity")

# SMILES 长度上限（2026-12-19）：防超长输入喂给 RDKit 解析拖慢/异常
SMILES_MAX = 2000


class DescriptorsIn(BaseModel):
    smiles: str = ""


class CompareIn(BaseModel):
    before: str = Field("", max_length=SMILES_MAX)
    after: str = Field("", max_length=SMILES_MAX)


def _polarity():
    try:
        return src_import("polarity")
    except Exception as exc:                          # noqa: BLE001
        raise HTTPException(500, f"极性模块不可用：{exc}")


@router.post("/descriptors")
def descriptors(p: DescriptorsIn) -> dict:
    smi = p.smiles.strip()
    if len(smi) > SMILES_MAX:
        raise HTTPException(400, f"SMILES 过长（上限 {SMILES_MAX} 字符）")
    result = _polarity().descriptors(smi)
    if "error" in result:
        raise HTTPException(400, result["error"])
    return {"ok": True, **result}


@router.post("/compare")
def compare(p: CompareIn) -> dict:
    before = p.before.strip()
    after = p.after.strip()
    if not before or not after:
        raise HTTPException(400, "需要 before 和 after 两个 SMILES")
    result = _polarity().compare(before, after)
    if "error" in result:
        raise HTTPException(400, result["error"])
    # groups 是 tuple 列表，JSON 序列化会变 list，这里显式转 dict 更清晰
    result["groups"] = [
        {"name": g[0], "before": g[1], "after": g[2], "delta": g[3]}
        for g in result.get("groups", [])
    ]
    return {"ok": True, **result}
