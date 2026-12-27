# -*- coding: utf-8 -*-
"""打公开版源码包与便携版 zip，输出到 _release/。

    python tools/make_releases.py

产物：
  _release/ELN2-src-<yyyymmdd>.zip
  _release/ELN2-portable-<yyyymmdd>.zip   （需先跑 tools/build_portable.py）
"""
from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REL = ROOT / "_release"
STAMP = datetime.now().strftime("%Y%m%d")
SKIP_DIRS = {".git", "_release", "_build", "dist", "__pycache__", "node_modules",
             "data", "user_backups", "密码找回"}
FORBIDDEN_NAMES = {"accounts.json", "sessions.json", "settings.json",
                   "cas_api.enc", "cas_api.json", "eln.db"}
_USER = "Users" + "/" + "super"
_WS = "D:" + "/workspace"
FORBIDDEN_TEXT = (_USER, _WS, "D:" + chr(92) + "workspace", "signature_" + "raw_")


def _bad_text(data: bytes) -> bool:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return any(s in text for s in FORBIDDEN_TEXT)


def scan_zip(path: Path) -> list[str]:
    bad = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            parts = n.split("/")
            # 只禁止顶层 data/ 与顶层 dist/；第三方库内的 data/ 目录属正常结构
            if (parts[0] in ("dist", "data") or
                    any(p in FORBIDDEN_NAMES or (p in (SKIP_DIRS - {"dist", "data"}))
                        for p in parts)):
                bad.append(n + "(禁止文件)")
            elif n.startswith("assets/signature_"):
                bad.append(n + "(签名素材)")
            elif _bad_text(z.read(n)):
                bad.append(n + "(含私密串)")
    return bad


def make_source() -> Path:
    REL.mkdir(parents=True, exist_ok=True)
    out = REL / f"ELN2-src-{STAMP}.zip"
    files = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        # 只排除顶层 dist（便携版构建产物）；ketcher/dist 与 frontend/dist 属于随包分发的构建产物
        if rel.parts[0] == "dist" or any(d in (SKIP_DIRS - {"dist"}) for d in rel.parts):
            continue
        if p.suffix.lower() in (".log", ".lnk", ".pyc"):
            continue
        if rel.as_posix() == "tools/make_releases.py":  # 自身含扫描特征串，不进包
            continue
        files.append((p, rel.as_posix()))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p, rel in files:
            z.write(p, rel)
    bad = scan_zip(out)
    if bad:
        out.unlink()
        raise SystemExit("源码包隐私扫描失败：" + ", ".join(bad[:10]))
    print(f"源码包: {out.name}  {len(files)} 文件  {out.stat().st_size/1048576:.1f} MB")
    return out


def make_portable() -> Path | None:
    app = ROOT / "dist" / "ELN2"
    if not (app / "ELN2.exe").is_file():
        print("跳过便携版打包：未找到 dist/ELN2/ELN2.exe（先跑 tools/build_portable.py）")
        return None
    REL.mkdir(parents=True, exist_ok=True)
    out = REL / f"ELN2-portable-{STAMP}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(app.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(ROOT / "dist")
            z.write(p, rel.as_posix())
        for name in ("LICENSE", "THIRD-PARTY-NOTICES.md", "README.md"):
            z.write(ROOT / name, name)
    bad = scan_zip(out)
    if bad:
        out.unlink()
        raise SystemExit("便携版隐私扫描失败：" + ", ".join(bad[:10]))
    print(f"便携版: {out.name}  {out.stat().st_size/1048576:.1f} MB")
    return out


if __name__ == "__main__":
    REL.mkdir(parents=True, exist_ok=True)
    make_source()
    make_portable()
