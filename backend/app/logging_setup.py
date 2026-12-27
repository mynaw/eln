# -*- coding: utf-8 -*-
"""统一日志：app.log（滚动）+ fatal.log（原生崩溃）。

桌面壳和 FastAPI 共用同一套，出问题先看 `data/app.log`；
如果是 python 解释器级别的崩溃（段错误、栈溢出），看 `data/fatal.log`。
"""
from __future__ import annotations

import faulthandler
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from .config import DATA_DIR

LOG_FILE = DATA_DIR / "app.log"
FATAL_FILE = DATA_DIR / "fatal.log"
_ready = False


def setup(logger_name: str = "eln2", level: int = logging.INFO) -> logging.Logger:
    """幂等初始化；多进程各自写同一个文件也没关系（追加模式）。"""
    global _ready
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(logger_name)
    if not _ready:
        handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3,
                                     encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s  %(levelname)-7s [%(process)d:%(threadName)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"))
        root = logging.getLogger("eln2")
        root.setLevel(level)
        root.addHandler(handler)
        # 桌面壳没有控制台，控制台 handler 只在有 stdout 时加
        if sys.stderr is not None:
            console = logging.StreamHandler()
            console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
            root.addHandler(console)
        try:
            faulthandler.enable(open(FATAL_FILE, "a", encoding="utf-8"))
        except (OSError, ValueError):
            pass
        _ready = True
    return logger


def logger() -> logging.Logger:
    return setup()


def install_excepthooks() -> None:
    """未捕获异常（主线程 / 子线程）一律落到 app.log，不再静默消失。"""
    log = logger()

    def hook(exc_type, exc, tb):
        log.critical("未捕获异常", exc_info=(exc_type, exc, tb))

    def thread_hook(args):
        log.critical("线程 %s 未捕获异常", getattr(args.thread, "name", "?"),
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = hook
    if hasattr(sys, "unhandled_exception_hook"):      # Python 3.8+
        import threading

        threading.excepthook = thread_hook


def log_text(msg: str, level: int = logging.INFO) -> None:
    logger().log(level, msg)


def env_summary() -> str:
    return (f"pid={os.getpid()} py={sys.version.split()[0]} exe={sys.executable} "
            f"frozen={getattr(sys, 'frozen', False)}")
