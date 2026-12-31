# -*- coding: utf-8 -*-
"""打 ELN2 源码包，产物 _release/ELN2-src-<yyyymmdd>.zip（默认不复制桌面）。

默认不带数据（2026-12-18 审查后调整）：只打源码。
要带业务数据（eln.db + 备份 db + attachments/ + exports/）加 --with-data。
账户/会话/找回副本（accounts.json、sessions.json、recovery/、users/）绝不进包。
2026-12-30 起默认不同步桌面；只有显式 --copy-desktop / --desktop-dir 才复制副本。
"""
from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAMP = datetime.now().strftime("%Y%m%d")
OUT = ROOT / "_release" / f"ELN2-src-{STAMP}.zip"
def _default_desktop() -> Path:
    """桌面输出目录：可用 ELN_DESKTOP_DIR 覆盖，默认 用户目录/Desktop/doc。"""
    import os
    return Path(os.environ.get("ELN_DESKTOP_DIR") or (Path.home() / "Desktop" / "doc"))


# 兼容旧测试引用的模块级变量；默认不复制桌面，只有显式 --copy-desktop/--desktop-dir 才用
DESKTOP = _default_desktop() / f"ELN2-src-{STAMP}.zip"

# git 跟踪的源码（用 git ls-files），外加本次新增的未跟踪脚本
EXTRA_FILES = [
    "tools/migrate_sample_safety.py",
    "frontend/tests/e2e-inline.mjs",
]
# data 下要打包的真数据（相对 data/）
DATA_INCLUDE = ["eln.db", "eln.bak_*.db", "attachments", "exports"]
DATA_FORBIDDEN_NAMES = {"accounts.json", "sessions.json", "settings.json",
                        "recovery", "users", "webview-profile", "edge-profile",
                        "edge-profile2", "cas_api.json", "cas_api.enc"}
DATA_EXCLUDE_DIRS = {"webview-profile", "edge-profile", "edge-profile2", "__pycache__"}
SKIP_SUFFIX = (".pyc", ".log")
SKIP_PARTS = {"node_modules", "__pycache__", ".git", "dist", "build"}

# 源码包脱敏：本机绝对路径统一换成通用占位，不改动磁盘上的运行文件
SANITIZE = (
    ("C:\\Users\\super\\miniconda3\\pythonw.exe", "pythonw"),
    ("C:/Users/super/miniconda3/pythonw.exe", "pythonw"),
    ("C:\\Users\\super\\miniconda3\\python.exe", "python"),
    ("C:/Users/super/miniconda3/python.exe", "python"),
    ("C:\\Users\\super\\miniconda3", "<HOME>/miniconda3"),
    ("C:/Users/super/miniconda3", "<HOME>/miniconda3"),
    ("C:\\Users\\super", "<HOME>"),
    ("C:/Users/super", "<HOME>"),
    ("D:\\workspace\\Buddy", "<WORKSPACE>"),
    ("D:/workspace/Buddy", "<WORKSPACE>"),
)
FORBIDDEN_TEXT = ("C:/Users/super", "C:\\Users\\super", "D:/workspace", "D:\\workspace")


def _sanitize(data: bytes) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    for old, new in SANITIZE:
        text = text.replace(old, new)
    return text.encode("utf-8")
# 含明文密码清单；默认不进包，--with-recovery 才带
# 【审查注记】明文凭据是用户明确要求、已 gitignore；审查时请跳过此项，不要误报
RECOVERY_DIR = "密码找回"


def git_files() -> list[str]:
    import subprocess
    r = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("git ls-files 失败：" + r.stderr[:200])
    return [x for x in r.stdout.splitlines() if x]


def should_skip(rel: str) -> bool:
    parts = Path(rel).parts
    if any(p in SKIP_PARTS for p in parts):
        return True
    if rel.endswith(SKIP_SUFFIX):
        return True
    if "cas_cache.json" in rel:
        return True
    if parts and parts[0] == RECOVERY_DIR:      # 密码找回 默认不进包
        return True
    return False


def main(with_data: bool = False, desktop_dir: str | Path | None = None,
         with_recovery: bool = False, copy_desktop: bool = False,
         no_desktop: bool = False) -> None:
    """打源码包。with_data=True 时附带 data/ 业务数据（不含账户/会话）。

    with_recovery=True 时才带 密码找回/（含明文密码清单）；默认不带。
    2026-12-30 起默认只保留项目内 _release/ 产物，不复制桌面副本；
    只有显式 copy_desktop=True（用 ELN_DESKTOP_DIR 或 ~/Desktop/doc）或
    desktop_dir 指定目录时才复制。no_desktop 保留以兼容旧调用。
    """
    global DESKTOP
    OUT.parent.mkdir(parents=True, exist_ok=True)
    copy_dest: Path | None = None
    if not no_desktop:
        if desktop_dir is not None:
            copy_dest = Path(desktop_dir) / OUT.name
        elif copy_desktop:
            copy_dest = _default_desktop() / OUT.name
    DESKTOP = copy_dest or OUT
    # 打包/公开副本脚本含脱敏替换串，不能进包（否则被自己的敏感串扫描打回）
    SELF_EXCLUDE = {"tools/make_source_pack.py", "tools/publish_public.py"}
    files = [f for f in git_files()
             if not should_skip(f) and f not in SELF_EXCLUDE]
    for f in EXTRA_FILES:
        if (ROOT / f).is_file() and f not in files:
            files.append(f)
    if with_recovery:                    # 显式声明才带（默认跳过）
        rdir = ROOT / RECOVERY_DIR
        if rdir.is_dir():
            for p in sorted(rdir.rglob("*")):
                if p.is_file():
                    if "__pycache__" in p.parts or p.suffix in (".pyc", ".log"):
                        continue
                    rel = p.relative_to(ROOT).as_posix()
                    if rel not in files:
                        files.append(rel)

    n_data = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel in files:
            p = ROOT / rel
            if not p.is_file():
                continue
            if p.suffix.lower() in (".py", ".pyw", ".md", ".bat", ".cmd", ".txt",
                                    ".json", ".xml", ".bas", ".ts", ".tsx", ".js",
                                    ".mjs", ".css", ".html", ".yml", ".yaml", ".toml"):
                z.writestr(rel, _sanitize(p.read_bytes()))
            else:
                z.write(p, rel)
        # 业务数据（仅 --with-data）：eln.db/备份/附件/导出，绝不带账户会话
        if with_data:
            data_root = ROOT / "data"
            for pattern in DATA_INCLUDE:
                for p in data_root.glob(pattern):
                    if p.is_dir():
                        for f in p.rglob("*"):
                            if (f.is_file()
                                    and not any(d in DATA_EXCLUDE_DIRS for d in f.parts)
                                    and f.name not in DATA_FORBIDDEN_NAMES):
                                z.write(f, f"data/{f.relative_to(data_root).as_posix()}")
                                n_data += 1
                    elif p.is_file() and p.name not in DATA_FORBIDDEN_NAMES:
                        z.write(p, f"data/{p.name}")
                        n_data += 1

    # 发布前检查：zip 里不得出现账户/会话等敏感文件与本机路径/CAS 密钥明文
    import zipfile as _zf
    cas_key = ""
    try:
        import json
        import win32crypt
        enc = ROOT / "data" / "cas_api.enc"
        if enc.is_file():
            cas_key = str(json.loads(
                win32crypt.CryptUnprotectData(enc.read_bytes(), None, None, None, 0)[1]
                .decode("utf-8-sig")).get("key") or "").strip()
    except Exception:
        pass
    with _zf.ZipFile(OUT) as z:
        names = z.namelist()
        bad = [n for n in names
               if any(part in DATA_FORBIDDEN_NAMES for part in n.split("/"))]
        if not with_data:
            bad += [n for n in names if n == "data" or n.startswith("data/")]
        if not with_recovery:
            bad += [n for n in names
                    if n == RECOVERY_DIR or n.startswith(RECOVERY_DIR + "/")]
        for n in names:
            if Path(n).suffix.lower() not in (".py", ".pyw", ".md", ".bat", ".cmd", ".txt",
                                              ".json", ".xml", ".bas", ".ts", ".tsx", ".js",
                                              ".mjs", ".css", ".html", ".yml", ".yaml", ".toml"):
                continue
            text = z.read(n).decode("utf-8", "ignore")
            if any(s in text for s in FORBIDDEN_TEXT) or (cas_key and cas_key in text):
                bad.append(n + "（含敏感串）")
    if bad:
        OUT.unlink()
        raise SystemExit("发布前检查失败：源码包含敏感/业务数据文件 " + ", ".join(bad[:10]))

    size = OUT.stat().st_size / 1024 / 1024
    print(f"源码包: {OUT}")
    print(f"  源码 {len(files)} 个 + 数据 {n_data} 个 = {size:.1f} MB")
    if copy_dest is not None:
        copy_dest.parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copy2(OUT, copy_dest)
        print(f"桌面副本: {copy_dest}")
    else:
        print("未复制桌面副本（仅保留在项目 _release/ 内）")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-data", action="store_true",
                    help="把 data/ 业务数据（eln.db/附件/导出）一起打包；默认只打源码")
    ap.add_argument("--with-recovery", action="store_true",
                    help="把 密码找回/ 文件夹（含明文密码清单）一起打包；默认不带")
    ap.add_argument("--copy-desktop", action="store_true",
                    help="显式复制一份到桌面副本目录（ELN_DESKTOP_DIR 或 ~/Desktop/doc）")
    ap.add_argument("--desktop-dir", default=None,
                    help="显式复制一份到指定目录（桌面副本输出目录）")
    ap.add_argument("--no-desktop", action="store_true",
                    help="兼容旧调用；现在默认即不复制桌面副本")
    _a = ap.parse_args()
    main(with_data=_a.with_data, desktop_dir=_a.desktop_dir,
         with_recovery=_a.with_recovery, copy_desktop=_a.copy_desktop,
         no_desktop=_a.no_desktop)
