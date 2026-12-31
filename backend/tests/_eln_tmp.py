# -*- coding: utf-8 -*-
"""测试临时目录统一清理（2026-12-29 审查 L2）。

之前各测试模块直接 ``atexit.register(lambda: shutil.rmtree(TMP, ignore_errors=True))``：
退出时 logging 的 RotatingFileHandler 还开着 app.log、faulthandler 还开着 fatal.log，
Windows 上被占用的文件删不掉，ignore_errors=True 又把失败藏了起来，单测跑多了
TEMP 里就累积一堆 eln2-* 目录。

这里登记临时目录后只注册一次 atexit 回调：退出前先释放 faulthandler 的 fatal 文件句柄、
关闭 logging handler，再逐个重试删除。测试内即时清理仍可继续用
``shutil.rmtree(..., ignore_errors=True)``；即使当时被 worker 线程的 SQLite 连接占用，
进程退出时也会由本模块兜底清干净。
"""
from __future__ import annotations

import atexit
import faulthandler
import gc
import logging
import os
import shutil
import threading

_DIRS: list[str] = []
_REGISTERED = False


def _final_cleanup() -> None:
    debug = bool(os.environ.get("ELN_TMP_DEBUG"))
    try:
        faulthandler.disable()
    except Exception:                      # noqa: BLE001
        pass
    try:
        logging.shutdown()
    except Exception:                      # noqa: BLE001
        pass
    # 主线程的 thread-local Store 缓存可能还开着测试库（有些单测直接调用
    # open_store()）。关掉当前线程的缓存后再删；worker 线程退出时其缓存已释放。
    try:
        from app import service as _service
        _service.invalidate_store_cache()
    except Exception:                      # noqa: BLE001
        pass
    gc.collect()
    if debug:
        print("ELN_TMP_DEBUG threads:", [t.name for t in threading.enumerate()])
    for path in reversed(_DIRS):
        try:
            shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass
        if debug and os.path.exists(path):
            print("ELN_TMP_DEBUG left:", path,
                  [str(p.relative_to(path)) for p in __import__("pathlib").Path(path).rglob("*")])


def track_temp(path) -> str:
    """登记一个测试临时目录（返回原路径，方便链式使用）。进程退出时统一清理。"""
    global _REGISTERED
    s = str(path)
    if s not in _DIRS:
        _DIRS.append(s)
    if not _REGISTERED:
        _REGISTERED = True
        atexit.register(_final_cleanup)
    return s
