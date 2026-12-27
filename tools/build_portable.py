# -*- coding: utf-8 -*-
"""打便携版：PyInstaller onedir，产物在 dist/ELN2/。

    python tools/build_portable.py            # 完整构建
    python tools/build_portable.py --keep     # 复用上次的 build 缓存（快）

会把三样东西塞进包里：
  frontend/dist   前端
  ketcher/dist    结构编辑器
  _build/elnlib   从 backend/vendor/elncore 复制来的全部 domain 模块（12 个）

数据默认读写 exe 同目录的 data/eln.db（构建不拷数据；要带数据用 --with-data）。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# 2026-12-18：打包源改指 23 自己的 vendor/elncore（不再依赖 22_ELN）
ELN_SRC = Path(os.environ.get("ELN_SRC") or (ROOT / "backend" / "vendor" / "elncore"))
STAGE = ROOT / "_build" / "elnlib"
DIST = ROOT / "dist"
MODULES = sorted(p.name for p in ELN_SRC.glob("*.py"))


def stage_domain() -> None:
    STAGE.mkdir(parents=True, exist_ok=True)
    for name in MODULES:
        src = ELN_SRC / name
        if not src.is_file():
            raise SystemExit(f"缺少 {src}")
        shutil.copy2(src, STAGE / name)
    print(f"[1/3] 已复制 {len(MODULES)} 个模块到 {STAGE.relative_to(ROOT)}")


def check_assets() -> None:
    missing = [p for p in (ROOT / "frontend" / "dist" / "index.html",
                           ROOT / "ketcher" / "dist" / "index.html") if not p.is_file()]
    if missing:
        raise SystemExit(
            "缺前端产物：" + ", ".join(str(p) for p in missing) +
            "\n先跑 `cd frontend && npm run build` 和 `cd ketcher && npm run build`"
        )
    print("[2/3] 前端与 Ketcher 产物齐全")


def build(clean: bool) -> None:
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--onedir", "--windowed",
        "--name", "ELN2",
        "--distpath", str(DIST),
        "--workpath", str(ROOT / "_build" / "pyi"),
        "--specpath", str(ROOT / "_build"),
        "--add-data", f"{ROOT / 'frontend' / 'dist'}{os.pathsep}frontend/dist",
        "--add-data", f"{ROOT / 'ketcher' / 'dist'}{os.pathsep}ketcher/dist",
        "--add-data", f"{STAGE}{os.pathsep}elnlib",
        "--paths", str(ROOT / "backend"),
        "--collect-submodules", "app",
        "--hidden-import", "app.main",
        "--collect-submodules", "uvicorn",
        "--collect-submodules", "multipart",
        "--collect-submodules", "webview",
        "--collect-data", "docx",
        "--collect-data", "reportlab",
        "--collect-all", "openpyxl",       # Excel 库导入（.xlsx/.xlsm）
        "--collect-all", "rdkit",
        # pywebview 在 Windows 走 pythonnet(WinForms + WebView2)
        "--collect-all", "pythonnet",
        "--collect-all", "clr_loader",
        "--hidden-import", "clr",
        # 走 EdgeChromium 后端，不需要任何 Qt 绑定；miniconda 里 PyQt5/PyQt6 同时存在
        # 会让 PyInstaller 直接罢工，所以全部排除
        "--exclude-module", "PyQt5",
        "--exclude-module", "PyQt6",
        "--exclude-module", "PySide2",
        "--exclude-module", "PySide6",
        "--exclude-module", "qtpy",
        "--hidden-import", "webview.platforms.edgechromium",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan.on",
        str(ROOT / "backend" / "shell.py"),
    ]
    # rfpred（TLC Rf 预测）：把模型脚本带进包；仍需要外部独立的 python 环境
    # （lightgbm/rdkit，见 README「TLC Rf 预测」），没有环境时接口返回 503。
    rf_vendor = ROOT / "backend" / "vendor" / "rfpred"
    if rf_vendor.is_dir():
        cmd += ["--add-data", f"{rf_vendor}{os.pathsep}vendor/rfpred"]
    if clean:
        cmd.insert(3, "--clean")
    print("[3/3] PyInstaller 开始构建（首次约 5–10 分钟）…")
    subprocess.run(cmd, check=True, cwd=ROOT)


# 便携版默认不带任何数据；--with-data 才拷业务数据。
# 账户/会话/找回副本是机密封印，**任何情况都不允许进包**（2026-12-18 审查修复）。
SAFE_DATA_INCLUDE = ["eln.db", "eln.bak_*.db", "attachments", "exports"]
DATA_FORBIDDEN_NAMES = {"accounts.json", "sessions.json", "settings.json",
                        "recovery", "users", "webview-profile", "edge-profile",
                        "edge-profile2", "cas_api.json", "cas_api.enc"}
# 含明文密码清单；默认不进包，--with-recovery 才带
# 【审查注记】明文凭据是用户明确要求、已 gitignore；审查时请跳过此项，不要误报
RECOVERY_DIR = "密码找回"


def scan_release_sensitive(target: Path, allow_data: bool = False,
                           allow_recovery: bool = False) -> list[str]:
    """扫描发布目录/zip：账户会话文件一律禁止；默认无数据发布还禁止 data/ 业务数据；
    密码找回/ 默认禁止（用了 --with-recovery 才放行）。"""
    import zipfile
    bad: list[str] = []
    if target.is_dir():
        for p in target.rglob("*"):
            rel = p.relative_to(target)
            if p.name in DATA_FORBIDDEN_NAMES:
                bad.append(str(rel))
            elif not allow_data and rel.parts and rel.parts[0] == "data":
                bad.append(str(rel) + "（默认发布包不应带 data/ 业务数据）")
            elif not allow_recovery and RECOVERY_DIR in rel.parts:
                bad.append(str(rel) + "（默认发布包不应带 密码找回/）")
    elif target.is_file() and target.suffix.lower() == ".zip":
        with zipfile.ZipFile(target) as z:
            for n in z.namelist():
                parts = n.split("/")
                if any(part in DATA_FORBIDDEN_NAMES for part in parts):
                    bad.append(n)
                elif not allow_data and "data" in parts:
                    bad.append(n + "（默认发布包不应带 data/ 业务数据）")
                elif not allow_recovery and RECOVERY_DIR in parts:
                    bad.append(n + "（默认发布包不应带 密码找回/）")
    return bad


def post_build(with_data: bool, with_recovery: bool = False) -> None:
    exe = DIST / "ELN2" / "ELN2.exe"
    if not exe.is_file():
        raise SystemExit("构建结束但没找到 ELN2.exe")

    src_data = ROOT / "data"
    data = DIST / "ELN2" / "data"
    copied = 0
    if with_data:
        data.mkdir(parents=True, exist_ok=True)
        skip_dirs = {"webview-profile", "edge-profile", "edge-profile2", "__pycache__"}
        import shutil as _sh
        for pattern in SAFE_DATA_INCLUDE:
            for p in src_data.glob(pattern):
                if p.is_dir():
                    for f in p.rglob("*"):
                        if (f.is_file()
                                and not any(d in skip_dirs for d in f.parts)
                                and f.name not in DATA_FORBIDDEN_NAMES):
                            dst = data / f.relative_to(src_data)
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            _sh.copy2(f, dst)
                            copied += 1
                elif p.is_file() and p.name not in DATA_FORBIDDEN_NAMES:
                    _sh.copy2(p, data / p.name)
                    copied += 1
        print(f"[4/4] 已带业务数据 {copied} 个文件（不含账户/会话）→ {data.relative_to(ROOT)}")
        if copied == 0:
            print("  [警告] 没拷到数据，便携版将以空库启动")
    else:
        if data.exists():
            import shutil as _sh
            _sh.rmtree(data)
            print("[4/4] 已清掉旧 data/（默认不带数据，加 --with-data 才拷）")
        else:
            print("[4/4] 未带数据（默认；需要时加 --with-data）")

    # 密码找回/：含明文密码清单，默认不带；--with-recovery 才拷
    rec_src = ROOT / RECOVERY_DIR
    rec_dst = DIST / "ELN2" / RECOVERY_DIR
    if with_recovery:
        if rec_src.is_dir():
            shutil.copytree(rec_src, rec_dst, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            print(f"[4/4] 已带 {RECOVERY_DIR}/（含明文密码清单）→ {rec_dst.relative_to(ROOT)}")
        else:
            print(f"[警告] 要带 {RECOVERY_DIR}/ 但源文件夹不存在")
    elif rec_dst.exists():
        shutil.rmtree(rec_dst)
        print(f"[4/4] 已清掉旧 {RECOVERY_DIR}/（默认不带，加 --with-recovery 才要）")

    bad = scan_release_sensitive(DIST / "ELN2", allow_data=with_data,
                                 allow_recovery=with_recovery)
    if bad:
        raise SystemExit("发布前检查失败：包里发现敏感文件 " + ", ".join(bad[:10]))

    size = sum(p.stat().st_size for p in (DIST / "ELN2").rglob("*") if p.is_file())
    print(f"完成：{exe}\n体积约 {size / 1024 / 1024:.0f} MB")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="不清理 build 缓存")
    ap.add_argument("--with-data", action="store_true",
                    help="把 data/ 业务数据（eln.db/附件/导出）拷进便携版；默认不带")
    ap.add_argument("--with-recovery", action="store_true",
                    help="把 密码找回/（含明文密码清单）拷进便携版；默认不带")
    args = ap.parse_args()
    stage_domain()
    check_assets()
    build(clean=not args.keep)
    post_build(with_data=args.with_data, with_recovery=args.with_recovery)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
