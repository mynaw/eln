# -*- coding: utf-8 -*-
"""清理 WebView2 / Edge 的浏览器缓存，保留 Cookie 与登录态。

背景：data/webview-profile、data/edge-profile* 长期运行会膨胀到几百 MB，
      但其中绝大部分是纯缓存（Cache / Code Cache / GPUCache / Crashpad 等）。
      这些删掉不影响数据库、Cookie、Local Storage，下次启动只是首次加载稍慢。
      （程序每次启动也会自动清一遍，这里供手动立即清理；缓存上限由
       `backend/app/profile_cache.py` 的统一常量控制。）

用法：
    python tools/clean_profile_cache.py            # 清理全部 profile 的缓存
    python tools/clean_profile_cache.py --dry-run  # 只看能省多少，不删
    python tools/clean_profile_cache.py --purge-all # 整个 profile 全删（会掉登录）
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from app.profile_cache import clean_profile, dir_size, profile_dirs  # noqa: E402

DATA = ROOT / "data"

# 使用这些 profile 的进程：清理前若仍在运行，可能造成半清理/登录态损坏
_WATCH_NAMES = (
    "pythonw.exe", "python.exe", "ELN2.exe",
    "msedgewebview2.exe", "msedge.exe", "EdgeWebView.exe",
)
_WATCH_LOWER = {n.lower() for n in _WATCH_NAMES}

_PS_QUERY = (
    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
    "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
    "Where-Object { $_.CommandLine } | "
    "Select-Object ProcessId, Name, CommandLine | ConvertTo-Json -Compress"
)


def _path_key(p: Path | str) -> str:
    """路径比较键（Windows 不区分大小写、斜杠方向统一）。"""
    try:
        text = str(Path(p).resolve())
    except OSError:
        text = str(p)
    return text.replace("/", "\\").rstrip("\\").lower()


def _query_processes() -> list[dict] | None:
    """用 PowerShell 读取进程命令行；读取失败返回 None（调用方退回保守检测）。"""
    if sys.platform != "win32":
        return []
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_QUERY],
            capture_output=True, timeout=20)
        out = proc.stdout.decode("utf-8", errors="replace").lstrip("\ufeff").strip()
        if proc.returncode != 0 or not out:
            return None
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else None
    except Exception:                              # noqa: BLE001
        return None


def _process_uses_profile(proc: dict, profiles: list[Path]) -> bool:
    """精确判断该进程命令行是否指向待清理的 profile 目录。"""
    name = str(proc.get("Name") or "").lower()
    if name not in _WATCH_LOWER and not name.startswith("msedgewebview2"):
        return False
    cmd = str(proc.get("CommandLine") or "").replace("/", "\\").lower()
    keys = [_path_key(p) for p in profiles]
    if name in ("msedgewebview2.exe", "msedge.exe", "edgewebview.exe"):
        return any(k and k in cmd for k in keys)
    # ELN2 本体 / python shell.py 不一定在命令行里显式带 profile 路径；
    # 它们默认使用 webview-profile，仅在目标列表里确实有该目录时才算命中。
    if not any(p.name.lower() == "webview-profile" for p in profiles):
        return False
    if name == "eln2.exe":
        return "--browser" not in cmd          # --browser 模式用 Edge 自己的 profile
    if name in ("python.exe", "pythonw.exe"):
        return "shell.py" in cmd
    return False


def _matching_processes(procs: list[dict], profiles: list[Path]) -> list[str]:
    found = set()
    for proc in procs:
        if not _process_uses_profile(proc, profiles):
            continue
        name = str(proc.get("Name") or "?")
        pid = proc.get("ProcessId")
        found.add(f"{name} (PID {pid})" if pid is not None else name)
    return sorted(found)


def _tasklist_names() -> list[str]:
    """读不到命令行时的保守兜底：只按进程名提示（可能误报无关 Edge/python）。"""
    if sys.platform != "win32":
        return []
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=10)
        out = proc.stdout.decode("gbk", errors="replace")
    except Exception:                              # noqa: BLE001
        return []
    names = set()
    for row in csv.reader(out.splitlines()):
        if not row:
            continue
        img = row[0].strip().lower()
        if img in _WATCH_LOWER or img.startswith("msedgewebview2"):
            names.add(row[0].strip())
    return sorted(names)


def running_profile_users(profiles: list[Path] | None = None) -> list[str]:
    """返回正在使用指定 profile 目录的进程（Windows）。非 Windows 返回空。

    优先按进程命令行里的 profile 路径精确匹配；PowerShell 不可用时退回按
    进程名保守提示（会多加标注，提示可能误报）。
    """
    if sys.platform != "win32":
        return []
    if profiles is None:
        profiles = profile_dirs(DATA)
    if not profiles:
        return []
    procs = _query_processes()
    if procs is not None:
        return _matching_processes(procs, profiles)
    return [f"{n}（无法读取命令行，保守检测，可能误报）" for n in _tasklist_names()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只统计不删除")
    ap.add_argument("--purge-all", action="store_true",
                    help="整个 profile 目录全删（会丢失登录态，慎用）")
    ap.add_argument("--include-optional", action="store_true",
                    help="同时清理 Service Worker / Crashpad（可能丢离线站点/崩溃诊断）")
    ap.add_argument("--force", action="store_true",
                    help="即使检测到 ELN2/Edge 仍在运行也强制清理")
    args = ap.parse_args()

    profiles = profile_dirs(DATA)
    if not profiles:
        print("没有找到 profile 缓存目录。")
        return 0

    users = running_profile_users(profiles)
    if users and not args.dry_run and not args.force:
        print("检测到以下进程可能正在使用 profile，请先关闭 ELN2 / Edge 再清理：")
        for u in users:
            print(f"  - {u}")
        print("确认已关闭后重新运行；或加 --force 强制清理（有登录态损坏风险）。")
        return 2

    print(f"找到 {len(profiles)} 个 profile 目录：{DATA}")
    total_freed = 0
    for prof in profiles:
        before = dir_size(prof)
        if args.purge_all:
            if not args.dry_run:
                shutil.rmtree(prof, ignore_errors=True)
            print(f"  {prof.name}: 整目录删除, {before/1048576:.0f} MB")
            total_freed += before
        else:
            removed, freed = clean_profile(prof, args.dry_run,
                                           include_optional=args.include_optional)
            total_freed += freed
            tag = "可释放" if args.dry_run else "已释放"
            print(f"  {prof.name}: {before/1048576:.0f} MB → 删 {removed} 个缓存目录, "
                  f"{tag} {freed/1048576:.0f} MB")
    verb = "可释放" if args.dry_run else "共释放"
    print(f"\n{verb} {total_freed/1048576:.0f} MB")
    if args.dry_run:
        print("（dry-run，未实际删除；去掉 --dry-run 执行）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
