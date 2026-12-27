# -*- coding: utf-8 -*-
"""TLC Rf 预测（rfpred，MIT）：用独立 Python 3.10 环境跑模型。

主程序是 Python 3.13，rfpred 依赖 lightgbm 且只测到 3.11，所以不把它装进主环境；
这里以子进程调用 `envs/rfpred/python.exe`，通过命令行传 JSON、stdout 收 JSON。

* 完全离线，模型随项目 vendor/rfpred 提供
* 环境缺失时返回 503，前端降级隐藏，不影响其它功能
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/rf")

HERE = Path(__file__).resolve().parent
VENDOR = HERE.parent / "vendor" / "rfpred"
RUNNER = VENDOR / "run_predict.py"

# rfpred 专用环境（与主 3.13 隔离）；可用环境变量覆盖
def _find_python() -> Path:
    """找 rfpred 专用环境；源码运行 / 便携版都能定位。"""
    if os.environ.get("ELN_RFPRED_PY"):
        return Path(os.environ["ELN_RFPRED_PY"])
    exe = Path(sys.executable)
    candidates = [
        exe.parent / "envs" / "rfpred" / "python.exe",          # miniconda 根/envs/
        exe.parent.parent / "envs" / "rfpred" / "python.exe",   # 通用回退
        Path.home() / "miniconda3" / "envs" / "rfpred" / "python.exe",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return candidates[-1]                                        # 没找到也给出明确路径


PY = _find_python()


class RfIn(BaseModel):
    smiles: str = Field("", max_length=2000)   # 2026-12-19：防超长输入喂给子进程
    solvent_a: str = "DCM"
    solvent_b: str = "MeOH"
    percent_a: float = 10.0


@router.post("/predict")
def predict_rf(p: RfIn) -> dict:
    if not p.smiles.strip():
        raise HTTPException(400, "需要提供 SMILES")
    if not RUNNER.is_file():
        raise HTTPException(503, "rfpred 未安装：缺 vendor/rfpred/run_predict.py")
    if not PY.is_file():
        raise HTTPException(503, "rfpred 环境未安装：需 conda create -n rfpred python=3.10 并装 lightgbm/rdkit")
    payload = {"smiles": p.smiles, "solvent_a": p.solvent_a,
               "solvent_b": p.solvent_b, "percent_a": p.percent_a}
    try:
        proc = subprocess.run(
            [str(PY), str(RUNNER), json.dumps(payload, ensure_ascii=False)],
            capture_output=True, text=True, timeout=15,
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Rf 预测超时")
    except OSError as exc:
        raise HTTPException(500, f"无法启动 rfpred：{exc}")
    try:
        out = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise HTTPException(500, f"rfpred 返回异常：{proc.stdout[:200]} {proc.stderr[:200]}")
    if not out.get("ok"):
        raise HTTPException(400, out.get("error", "预测失败"))
    return {"ok": True, "rf": out["rf"], **payload}


@router.get("/status")
def rf_status() -> dict:
    return {"ok": True, "available": RUNNER.is_file() and PY.is_file(),
            "python": str(PY)}
