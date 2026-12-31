# -*- coding: utf-8 -*-
"""统一日志：app.log / ui.log（滚动）+ fatal.log（原生崩溃）。

桌面壳和 FastAPI 共用同一套，出问题先看 `data/app.log`；
如果是 python 解释器级别的崩溃（段错误、栈溢出），看 `data/fatal.log`。

界面不提供日志查看入口；排查请用本机只读工具 `python tools\\eln_diag.py`。
所有文本日志落盘前都会脱敏（ticket、口令、Cookie、Authorization 等）。
"""
from __future__ import annotations

import faulthandler
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import DATA_DIR
from .log_redact import RedactingFilter, RedactingFormatter, redact_sensitive

LOG_FILE = DATA_DIR / "app.log"
UI_LOG_FILE = DATA_DIR / "ui.log"
FATAL_FILE = DATA_DIR / "fatal.log"
UI_LOGGER_NAME = "eln2.ui"
_DEFAULT_MAX_BYTES = 1_000_000
_DEFAULT_BACKUPS = 3
_ready = False


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        value = default
    return max(lo, min(hi, value))


def _log_limits() -> tuple[int, int]:
    """滚动参数：默认 1MB × 3 份历史（约 4MB/文件）；可用环境变量调整。"""
    return (
        _env_int("ELN_LOG_MAX_BYTES", _DEFAULT_MAX_BYTES, 10_000, 100_000_000),
        _env_int("ELN_LOG_BACKUPS", _DEFAULT_BACKUPS, 1, 20),
    )


def _rotate_at_startup(path: Path, max_bytes: int, backups: int) -> None:
    """faulthandler 不走 logging，只能在启动时按同样规则轮转一次 fatal.log。"""
    try:
        if not path.is_file() or path.stat().st_size <= max_bytes:
            return
        oldest = path.with_name(f"{path.name}.{backups}")
        oldest.unlink(missing_ok=True)
        for i in range(backups, 1, -1):
            src = path.with_name(f"{path.name}.{i - 1}")
            dst = path.with_name(f"{path.name}.{i}")
            if src.exists():
                os.replace(src, dst)
        os.replace(path, path.with_name(f"{path.name}.1"))
    except OSError:
        pass


def _uvicorn_filter() -> None:
    """uvicorn 访问日志默认写到控制台，且会带完整 query（含 ticket=）。

    setup() 在应用导入时执行，晚于 uvicorn 的 logging 配置；给其 logger 加
    RedactingFilter 后，访问日志里的 path/query 参数会在格式化前被脱敏。
    """
    for name in ("uvicorn.access", "uvicorn.error"):
        lg = logging.getLogger(name)
        if not any(isinstance(f, RedactingFilter) for f in lg.filters):
            lg.addFilter(RedactingFilter())


def setup(logger_name: str = "eln2", level: int = logging.INFO) -> logging.Logger:
    """幂等初始化；多进程各自写同一个文件也没关系（追加模式）。"""
    global _ready
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(logger_name)
    if not _ready:
        max_bytes, backups = _log_limits()
        fmt = "%(asctime)s  %(levelname)-7s [%(process)d:%(threadName)s] %(message)s"
        datefmt = "%Y-%m-%d %H:%M:%S"
        handler = RotatingFileHandler(LOG_FILE, maxBytes=max_bytes,
                                      backupCount=backups, encoding="utf-8")
        handler.setFormatter(RedactingFormatter(fmt, datefmt=datefmt))
        handler.addFilter(RedactingFilter())
        root = logging.getLogger("eln2")
        root.setLevel(level)
        root.addFilter(RedactingFilter())       # 也保护传播到 root 的其它 handler
        root.addHandler(handler)
        # 桌面壳没有控制台，控制台 handler 只在有 stdout 时加
        if sys.stderr is not None:
            console = logging.StreamHandler()
            console.setFormatter(RedactingFormatter("%(levelname)s %(message)s"))
            root.addHandler(console)

        # 前端挂载心跳：也从直接 open 改为滚动文件，避免 ui.log 无限增长。
        ui = logging.getLogger(UI_LOGGER_NAME)
        ui.setLevel(logging.INFO)
        ui.propagate = False
        ui.addFilter(RedactingFilter())
        ui_handler = RotatingFileHandler(UI_LOG_FILE, maxBytes=max_bytes,
                                         backupCount=backups, encoding="utf-8")
        ui_handler.setFormatter(RedactingFormatter("%(asctime)s  %(message)s", datefmt=datefmt))
        ui_handler.addFilter(RedactingFilter())
        ui.addHandler(ui_handler)

        _rotate_at_startup(FATAL_FILE, max_bytes, backups)
        try:
            faulthandler.enable(open(FATAL_FILE, "a", encoding="utf-8"))
        except (OSError, ValueError):
            pass
        _uvicorn_filter()
        _ready = True
    return logger


def logger() -> logging.Logger:
    return setup()


def append_ui_line(line: str) -> None:
    """写一条界面心跳（用户代理等）；由 UI 日志的滚动 handler 负责脱敏/轮转。"""
    setup()
    logging.getLogger(UI_LOGGER_NAME).info("%s", redact_sensitive(str(line)))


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
