# -*- coding: utf-8 -*-
"""药剂表补充「库存与安全 / 法规合规」字段（幂等，可重复运行）。

来源：
  - 开源系统 Chimithèque / Organilab / Open Enventory 的库存字段
  - 中国《危险化学品安全管理条例》第23-25条（流向记录、出入库登记、双人双锁）
    + 易制毒/易制爆化学品管理条例（备案编号、储存要求）
只加列，不改现有数据。用法：python tools/migrate_sample_safety.py [db路径]
"""
import sqlite3
import sys
from pathlib import Path

# (列名, SQLite 类型, 中文说明)
NEW_COLS = [
    ("supplier",       "TEXT",    "供应商"),
    ("batch",          "TEXT",    "生产批号"),
    ("expiry_date",    "TEXT",    "有效期至"),
    ("storage_cond",   "TEXT",    "储存条件"),
    ("opened_date",    "TEXT",    "开封日期"),
    ("stock_min",      "TEXT",    "库存下限"),
    ("hazard",         "TEXT",    "GHS危险性"),
    ("sds_url",        "TEXT",    "SDS安全技术说明书链接"),
    ("hazard_class",   "TEXT",    "危化品类别"),
    ("control_type",   "TEXT",    "管制类别(易制毒/易制爆/剧毒)"),
    ("filing_no",      "TEXT",    "备案编号"),
    ("dual_lock",      "INTEGER", "双人双锁(0否1是)"),
]


def migrate(db: Path):
    if not db.exists():
        print(f"SKIP 不存在: {db}"); return
    con = sqlite3.connect(db)
    have = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
    added = []
    for name, typ, _ in NEW_COLS:
        if name in have:
            continue
        con.execute(f"ALTER TABLE samples ADD COLUMN {name} {typ}")
        added.append(name)
    con.commit()
    # 校验
    now = {r[1] for r in con.execute("PRAGMA table_info(samples)")}
    missing = [n for n, _, _ in NEW_COLS if n not in now]
    con.close()
    print(f"DB {db}: added={len(added)} {added} | missing={missing}")
    if missing:
        raise SystemExit(1)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        migrate(Path(sys.argv[1]))
    else:
        root = Path(__file__).resolve().parent.parent
        for db in [root / "data" / "eln.db", root / "_test" / "eln.db"]:
            migrate(db)
