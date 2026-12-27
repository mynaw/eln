# -*- coding: utf-8 -*-
"""WebView2 / Edge profile 缓存清理与体积控制（2026-12-19）。

背景：`data/webview-profile`、`data/edge-profile*` 长期使用会膨胀到几百 MB
（HTTP Cache、V8 Code Cache、崩溃转储、Edge 指标/模型等），但真正的业务数据
（eln.db / attachments / exports / 配置）只有几 MB。这些缓存删掉只会让下次
首次加载稍慢，**不影响 Cookie / Local Storage / IndexedDB 的登录态**。

本模块供两处共用：
  * `backend/shell.py`：启动前清纯缓存 + 给 WebView2 加磁盘缓存上限参数；
  * `tools/clean_profile_cache.py`：手动清理 / --dry-run / --purge-all。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

# 纯缓存目录名：删掉不影响登录态（Cookie 在 Network/Cookies，Local Storage 等保留）
CACHE_DIR_NAMES = {
    # Chromium / WebView2 纯缓存
    "Cache", "Code Cache", "GPUCache", "DawnWebGPUCache",
    "DawnGraphiteCache", "ShaderCache", "GrShaderCache",
    "GraphiteDawnCache", "component_crx_cache", "Subresource Filter",
    # Edge 备用窗口下载的指标与组件模型
    "Edge Entity Extraction", "DeferredBrowserMetrics", "BrowserMetrics",
    "EdgeLanguageDetectionModel",
}

# 可选清理项（可能含离线站点数据 / 崩溃诊断，默认不删，由调用方显式开启）：
#   Service Worker 可能保存离线站点缓存；Crashpad 是崩溃诊断转储。
OPTIONAL_CACHE_DIR_NAMES = {"Service Worker", "Crashpad"}

# WebView2 启动参数：限制 HTTP 磁盘缓存与音视频缓存上限（MB）
WEBVIEW_CACHE_LIMIT_MB = 64
WEBVIEW_MEDIA_CACHE_MB = 16

def dir_size(path: Path) -> int:
    """目录（或文件）总字节数；单个文件 stat 失败就跳过。"""
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def clean_profile(profile: Path, dry_run: bool = False,
                 include_optional: bool = False) -> tuple[int, int]:
    """删除 profile 下的纯缓存目录；返回 (删除目录数, 释放字节数)。

    top-down 遍历：命中父目录后不再进入其子目录（避免重复统计/删完再碰子项）。
    include_optional=True 才额外删 Service Worker / Crashpad（默认保留）。
    """
    removable = set(CACHE_DIR_NAMES)
    if include_optional:
        removable |= OPTIONAL_CACHE_DIR_NAMES
    removed, freed = 0, 0
    if not profile.is_dir():
        return removed, freed
    for root, dirs, _files in os.walk(profile):
        for name in list(dirs):
            if name not in removable:
                continue
            child = Path(root) / name
            size = dir_size(child)
            if not dry_run:
                try:
                    shutil.rmtree(child)
                except OSError:
                    continue
            removed += 1
            freed += size
            dirs.remove(name)          # 不进入已删除/将删除的目录
    return removed, freed


def profile_dirs(data_dir: Path) -> list[Path]:
    """data 下所有 *profile* 目录（webview-profile / edge-profile / edge-profile2）。"""
    if not data_dir.is_dir():
        return []
    return sorted(d for d in data_dir.glob("*profile*") if d.is_dir())


def prepare_webview_profile(profile: Path) -> tuple[int, int]:
    """启动前调用：清掉纯缓存（保留 Cookie / Local Storage / IndexedDB）。

    返回 (删除目录数, 释放字节数)。profile 不存在会先创建。
    """
    profile.mkdir(parents=True, exist_ok=True)
    return clean_profile(profile)


def webview_args(existing: str = "", disable_gpu: bool = True) -> str:
    """拼 WebView2 启动参数：保留已有参数，补齐缓存上限与 GPU 策略。"""
    tokens = (existing or "").split()
    for token in (
        f"--disk-cache-size={WEBVIEW_CACHE_LIMIT_MB * 1024 * 1024}",
        f"--media-cache-size={WEBVIEW_MEDIA_CACHE_MB * 1024 * 1024}",
    ):
        if token not in tokens and not any(
                t.startswith(token.split("=", 1)[0] + "=") for t in tokens):
            tokens.append(token)
    if disable_gpu and "--disable-gpu" not in tokens:
        tokens.append("--disable-gpu")
    return " ".join(tokens)
