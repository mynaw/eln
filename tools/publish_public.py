# -*- coding: utf-8 -*-
"""从 23_ELN2 构建 14_ELN_public 的净化公开副本（无历史、无私密数据）。

用法（在 23_ELN2 下）：
    python tools/publish_public.py

只复制 git 跟踪文件 + 前端/Ketcher 构建产物，按排除清单剔除生产数据、
签名素材、密钥、备份、日志、依赖目录，并脱敏本机绝对路径。
本脚本自身不进公开副本。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
DST = SRC.parent / "14_ELN_public"

# 目录级排除（相对项目根）
EXCLUDE_DIRS = {
    "data", "user_backups", "_backups", "_release", "_test", "_shots",
    "密码找回", "__pycache__", "node_modules", "dist", "_build",
    "frontend/node_modules", "ketcher/node_modules",
    "vendor/ketcher-app/node_modules", "vendor/ketcher-app/src",
    ".git", ".venv", "venv",
}
# 文件/前缀级排除
EXCLUDE_FILES = {
    "tools/make_source_pack.py",       # 含本机路径替换串
    "tools/publish_public.py",         # 本脚本
    "tools/make_signatures.py",        # 签名生成工具（公开版不含签名）
    "backend/tests/test_zzzz_signature.py",  # 断言签名素材存在
    "ELN2.lnk", "ELN.template.lnk",
}
EXCLUDE_PATTERNS = (
    "assets/signature_",               # 手写签名 PNG / 原始照片
    "*.lnk", "*.log", "*.pem", "*.key",
    "cas_api.enc", "cas_cache.json", "accounts.json", "sessions.json",
    "settings.json", "eln.db", "eln.db-wal", "eln.db-shm",
)
# 构建产物中需要随公开版分发的目录（源码包排除，便携版需要）
BUILD_DIRS = ("frontend/dist", "ketcher/dist")

TEXT_EXT = {".py", ".pyw", ".md", ".bat", ".cmd", ".txt", ".json", ".xml",
            ".bas", ".ts", ".tsx", ".js", ".mjs", ".css", ".html", ".yml",
            ".yaml", ".toml", ".cfg", ".ini", ".svg", ".gitattributes", ".gitignore"}

SANITIZE = (
    ("C:\\Users\\super\\Desktop\\doc", "<DESKTOP>/doc"),
    ("C:/Users/super/Desktop/doc", "<DESKTOP>/doc"),
    ("C:\\Users\\super\\miniconda3", "<PYTHON>"),
    ("C:/Users/super/miniconda3", "<PYTHON>"),
    ("C:\\Users\\super", "<HOME>"),
    ("C:/Users/super", "<HOME>"),
    ("D:\\workspace\\Buddy\\23_ELN2", "<APP>"),
    ("D:/workspace/Buddy/23_ELN2", "<APP>"),
    ("D:\\workspace\\Buddy", "<WORKSPACE>"),
    ("D:/workspace/Buddy", "<WORKSPACE>"),
    ("480234339@qq.com", "<AUTHOR_EMAIL>"),
)
# 只扫真实私密串；代码中引用配置文件名（cas_api.enc、signature_1.png 等）属正常逻辑
FORBIDDEN = ("Users\\super", "Users/super", "D:/workspace", "D:\\workspace",
             "480234339", "qq.com", "signature_raw_", "C:\\Users", "C:/Users")


def excluded(rel: str) -> bool:
    p = Path(rel)
    parts = p.parts
    if any(d in EXCLUDE_DIRS for d in parts):
        return True
    if rel in EXCLUDE_FILES or p.name in EXCLUDE_FILES:
        return True
    for pat in EXCLUDE_PATTERNS:
        if pat.startswith("assets/"):
            if rel.startswith(pat):
                return True
        elif p.match(pat):
            return True
    return False


def sanitize(data: bytes) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    for old, new in SANITIZE:
        text = text.replace(old, new)
    return text.encode("utf-8")


def git_tracked() -> list[str]:
    r = subprocess.run(["git", "ls-files"], cwd=SRC, capture_output=True,
                       text=True, encoding="utf-8", check=True)
    return [x for x in r.stdout.splitlines() if x]


def build_tree() -> list[str]:
    files = [f for f in git_tracked() if not excluded(f)]
    for b in BUILD_DIRS:
        base = SRC / b
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.is_file():
                    files.append(p.relative_to(SRC).as_posix())
    return sorted(set(files))


def clean_dst() -> None:
    DST.mkdir(parents=True, exist_ok=True)
    for p in DST.iterdir():
        if p.name == ".git":
            continue
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()


def main() -> None:
    files = build_tree()
    clean_dst()
    for rel in files:
        src = SRC / rel
        if not src.is_file():
            continue
        dst = DST / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        if src.suffix.lower() in TEXT_EXT or src.name in (".gitignore", ".gitattributes"):
            data = sanitize(data)
        dst.write_bytes(data)

    # 发布说明与许可证（由 write_docs 生成）
    from publish_docs import write_docs
    write_docs(DST)

    # 最终隐私扫描
    bad = []
    for p in DST.rglob("*"):
        if not p.is_file() or ".git" in p.parts:
            continue
        rel = p.relative_to(DST).as_posix()
        if any(s in rel for s in ("signature_", "eln.db", "cas_api.enc", "accounts.json")):
            bad.append(rel + "(文件名)")
            continue
        if p.suffix.lower() in TEXT_EXT or p.name in (".gitignore", ".gitattributes"):
            try:
                text = p.read_text("utf-8")
            except UnicodeDecodeError:
                continue
            for s in FORBIDDEN:
                if s in text:
                    bad.append(rel + "含" + s)
                    break
    if bad:
        raise SystemExit("公开副本隐私扫描失败：" + ", ".join(bad[:20]))
    print(f"公开副本已生成：{DST}（{len(files)} 个源文件 + 说明文档）")
    print("隐私扫描通过：无生产库/签名/密钥/本机路径")


if __name__ == "__main__":
    main()
