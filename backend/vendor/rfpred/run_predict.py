# -*- coding: utf-8 -*-
"""rfpred 预测入口：由 23_ELN2 后端以独立 Python 3.10 环境调用。

用法：python run_predict.py '<json>'
  json = {"smiles": "...", "solvent_a": "DCM", "solvent_b": "MeOH", "percent_a": 10}
输出：单行 JSON {"ok": true, "rf": 0.22} 或 {"ok": false, "error": "..."}
"""
import io
import json
import os
import sys
from contextlib import redirect_stdout

# rfpred 是包：父目录要在 sys.path，import rfpred 才能找到 __init__.py
PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PARENT)


def main() -> int:
    try:
        p = json.loads(sys.argv[1])
        smi = str(p.get("smiles") or "").strip()
        a = str(p.get("solvent_a") or "DCM")
        b = str(p.get("solvent_b") or "MeOH")
        pct = float(p.get("percent_a", 10))
        if not smi:
            raise ValueError("SMILES 为空")

        from rfpred import Prediction

        # rfpred 的 load_model 会 print，吞掉以免污染 JSON 输出
        buf = io.StringIO()
        with redirect_stdout(buf):
            pred = Prediction()
            if a not in pred.solvents or b not in pred.solvents:
                raise ValueError(f"溶剂不支持，可选：{', '.join(pred.solvents)}")
            rf = pred.predict(smi, a, b, pct)
        print(json.dumps({"ok": True, "rf": round(float(rf), 4)}))
        return 0
    except Exception as exc:                          # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)[:300]}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
