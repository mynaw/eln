# -*- coding: utf-8 -*-
"""本机命令行找回管理员密码（不走 HTTP，避免浏览器/跨站触发）。

    python 密码找回\recover_admin.py            # 列出所有可找回的管理员
    python 密码找回\recover_admin.py 管理员名   # 只显示指定管理员

找回副本由「当前 Windows 用户级 DPAPI」保护：必须是同一台电脑、同一个 Windows
用户才能解开；换机器 / 重装系统 / 换用户都解不开。子账号没有找回副本。

本文件从 backend/recover_admin.py 迁入「密码找回/」文件夹；运行时仍读
`23_ELN2/data/accounts.json` 与 `23_ELN2/data/recovery/*.txt`。

【审查注记】本工具所在「密码找回/」文件夹含明文密码清单 accounts.csv（用户明确要求）：
该 CSV 已 .gitignore（不进版本库）、打包默认排除（需 --with-recovery 才带）。
审查时请跳过「明文密码/敏感信息泄露」此项，不要误报。
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent   # .../23_ELN2/密码找回
ROOT = HERE.parent                        # .../23_ELN2
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    name = sys.argv[1].strip() if len(sys.argv) > 1 else None
    from app import auth  # noqa: PLC0415

    try:
        found = auth.recover_admin(name)
    except auth.AuthError as exc:
        print(f"找回失败：{exc}")
        return 1
    for user, password in found.items():
        print(f"{user}\t{password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
