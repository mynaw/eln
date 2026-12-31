# -*- coding: utf-8 -*-
"""桌面壳：本机起服务 → WebView2 窗口。

稳定性相关的几件事都在这里：
  * 所有过程与异常写 data/app.log（滚动 3×1MB），解释器级崩溃写 data/fatal.log
  * 单实例锁：重复双击不再开第二个窗口，而是把已有窗口抬到前面
  * uvicorn 线程看门狗：服务线程死了自动重启并记录
  * 窗口意外关闭（WebView2 崩溃）会被识别（存活 < 8 秒），自动重开一次
  * 窗口按屏幕居中并强制 show/restore，避免出现在 (-25600,-25600)

    python backend/shell.py            # 默认 WebView2 窗口
    python backend/shell.py --browser  # Edge 应用窗口（备用）
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

FROZEN = bool(getattr(sys, "frozen", False))
BASE = Path(sys.executable).resolve().parent if FROZEN else HERE.parent

from app.logging_setup import env_summary, install_excepthooks, log_text, logger  # noqa: E402
from app import profile_cache  # noqa: E402

MUTEX_NAME = "Local\\ELN2_SingleInstance"
_mutex_handle = None
_server = None


# ---------------------------------------------------------------- 基础工具

def screen_size() -> tuple[int, int]:
    try:
        u = ctypes.windll.user32
        return int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))
    except Exception:                                   # noqa: BLE001
        return 1366, 768


def find_window(title: str = "ELN 2.0"):
    """找真正的 ELN 主窗口。

    不能用 FindWindowW(None, title) 就完事：桌面上的 ELN2.lnk 快捷方式会让
    explorer.exe 也出现一个标题同为「ELN 2.0」的 136x38 小窗口，FindWindow
    常常先命中它。结果：第二次双击时 focus_existing 抬的是 Explorer 的小窗，
    真正的 ELN 窗口没被激活，用户看到的就是「双击没反应 / 假死」。
    所以枚举所有顶层窗口，标题匹配之外还要求是个像样的窗口（>=800x500）。
    """
    u = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found = 0

    def cb(hwnd, _):
        nonlocal found
        if not u.IsWindowVisible(hwnd):
            return True
        n = u.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        if title not in buf.value:
            return True
        r = wintypes.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        if (r.right - r.left) >= 800 and (r.bottom - r.top) >= 500:
            found = hwnd
            return False                      # 找到了，停止枚举
        return True

    try:
        u.EnumWindows(WNDENUMPROC(cb), 0)
    except Exception:                                   # noqa: BLE001
        return 0
    return found


def focus_existing() -> bool:
    hwnd = find_window()
    if not hwnd:
        return False
    try:
        u = ctypes.windll.user32
        u.ShowWindow(hwnd, 9)          # SW_RESTORE
        u.SetForegroundWindow(hwnd)
        return True
    except Exception:                                   # noqa: BLE001
        return False


def acquire_single_instance() -> bool:
    """第二个实例返回 False（并尽量把已有窗口抬起来）。"""
    global _mutex_handle
    try:
        k32 = ctypes.windll.kernel32
        _mutex_handle = k32.CreateMutexW(None, False, MUTEX_NAME)
        return k32.GetLastError() != 183            # ERROR_ALREADY_EXISTS
    except Exception:                                   # noqa: BLE001
        return True                                 # 拿不到锁就别拦着用户


def release_single_instance() -> None:
    """主动释放单实例互斥锁。

    关键：窗口异常退出后如果卡在模态对话框、`main()` 不返回，进程不会退出，
    互斥锁就一直被持有 → 下次启动被"已有实例但没找到窗口"挡住，形成僵尸占锁。
    进程正常退出时 OS 也会回收句柄，但这里主动释放可覆盖"卡住不退出"的场景。
    """
    global _mutex_handle
    if _mutex_handle:
        try:
            ctypes.windll.kernel32.CloseHandle(_mutex_handle)
        except Exception:                               # noqa: BLE001
            pass
        _mutex_handle = None


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = int(s.getsockname()[1])
    s.close()
    return port


# ---------------------------------------------------------------- 服务

def serve(port: int):
    global _server
    import uvicorn

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout

    # 不信任 X-Forwarded-*：桌面壳仅服务本机 WebView，但同机反代仍可能透传
    # 转发头；关闭后 request.client.host 始终是真实 socket peer。
    config = uvicorn.Config("app.main:app", host="127.0.0.1", port=port,
                            log_level="warning", log_config=None,
                            proxy_headers=False)
    _server = uvicorn.Server(config)
    threading.Thread(target=_server.run, name="uvicorn", daemon=True).start()
    for _ in range(240):
        if _server.started:
            return _server
        time.sleep(0.05)
    raise RuntimeError("本地服务没能在 12 秒内启动")


def watchdog(port: int) -> None:
    """服务线程死掉就重启；连端口都不通超过 30 秒也要记一笔。"""
    global _server
    log = logger()
    dead_since = 0.0
    restarts = 0
    while True:
        time.sleep(5)
        alive = _server is not None and _server.started and any(
            t.name == "uvicorn" and t.is_alive() for t in threading.enumerate())
        if alive:
            dead_since = 0.0
            continue
        if not dead_since:
            dead_since = time.time()
            log.error("uvicorn 线程已退出，准备重启")
        elif time.time() - dead_since > 30:
            log.error("服务已停止 30 秒以上，停止重启（restarts=%s）", restarts)
            return
        if restarts < 3:
            try:
                serve(port)
                restarts += 1
                log.warning("uvicorn 已重启（第 %s 次），端口 %s", restarts, port)
            except Exception:                           # noqa: BLE001
                log.exception("重启 uvicorn 失败")
                time.sleep(3)
        else:
            return


# ---------------------------------------------------------------- Edge 备用

def open_edge_app(url: str) -> None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    exe = next((p for p in candidates if os.path.isfile(p)), None)
    if not exe:
        raise RuntimeError("找不到 Microsoft Edge")
    log_text("启动 Edge 应用窗口：" + url)
    subprocess.Popen([exe, f"--app={url}", "--window-size=1400,900",
                      "--no-first-run", "--no-default-browser-check"], close_fds=True)
    for _ in range(60):
        if find_window():
            break
        time.sleep(0.5)
    while find_window():
        time.sleep(1.5)
    log_text("Edge 窗口已关闭，退出")


# ---------------------------------------------------------------- 主流程

DOWNLOAD_DIR = BASE / "Downloads"


def _patch_download_dialog() -> None:
    """WebView2「另存为」：默认落到项目内 Downloads/，且弹框时主窗口一定在前。

    pywebview 6.2 的 EdgeChrome.on_download_starting 从注册表读 Windows 用户
    下载目录做 InitialDirectory，并直接用 SaveFileDialog.ShowDialog；主窗口若无
    焦点，对话框会藏在后面/只在任务栏闪烁，用户以为「点了导出没反应」
    （实测 2026-11-25）。这里在运行期替换原方法：把 InitialDirectory 指到
    BASE/Downloads（不存在则创建），弹框前置前主窗口；不动 site-packages，
    也不改系统注册表下载目录。pywebview 升级后字段不兼容则回退原方法。
    """
    log = logger()
    try:
        from webview import settings as webview_settings
        from webview.platforms import edgechromium
        from webview.platforms.edgechromium import EdgeChrome

        # pywebview 6.2.1 的 ALLOW_DOWNLOADS 默认为 False：不打开它，
        # EdgeChrome.on_download_starting 第一行就 args.Cancel=True 静默丢弃
        # 所有下载（后端成功打包但既不弹保存框也不落盘）。
        webview_settings["ALLOW_DOWNLOADS"] = True

        original = EdgeChrome.on_download_starting
        WinForms = edgechromium.WinForms

        def patched(self, sender, args):
            try:
                if not webview_settings.get("ALLOW_DOWNLOADS", True):
                    log.info("下载被 ALLOW_DOWNLOADS 关闭")
                    args.Cancel = True
                    return
                log.info("下载开始：%s", getattr(args, "ResultFilePath", ""))
                DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
                dialog = WinForms.SaveFileDialog()
                dialog.InitialDirectory = str(DOWNLOAD_DIR)
                dialog.Filter = (
                    self.pywebview_window.localization["windows.fileFilter.allFiles"]
                    + " (*.*)|*.*"
                )
                dialog.RestoreDirectory = True
                dialog.FileName = os.path.basename(args.ResultFilePath)
                form = getattr(self, "form", None)
                if form is not None:
                    form.Activate()
                    form.BringToFront()
                    form.TopMost = True
                try:
                    result = dialog.ShowDialog(form)
                finally:
                    if form is not None:
                        form.TopMost = False
                if result == WinForms.DialogResult.OK:
                    args.ResultFilePath = dialog.FileName
                    log.info("下载已保存：%s", dialog.FileName)
                else:
                    args.Cancel = True
                    log.info("下载对话框已取消")
            except Exception:                           # noqa: BLE001
                log.exception("自定义下载目录失败，回退原行为")
                return original(self, sender, args)

        EdgeChrome.on_download_starting = patched
        log.info("已挂载导出保存对话框补丁（默认目录 %s）", DOWNLOAD_DIR)
    except Exception:                                   # noqa: BLE001
        log.exception("下载对话框补丁未挂载（pywebview 版本变化？）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser", action="store_true", help="用 Edge 应用窗口")
    args = ap.parse_args()

    install_excepthooks()
    log = logger()
    log.info("=== 启动 %s ===", env_summary())

    if not acquire_single_instance():
        if focus_existing():
            log.info("已有实例在运行，已把窗口抬到前面，本实例退出")
        else:
            log.info("已有实例在运行但没找到窗口，本实例退出")
        return 0

    # 老 Intel 驱动上 WebView2 的 GPU 进程偶发崩溃 → 默认关掉 GPU 合成；
    # 需要的话设 ELN_WEBVIEW_GPU=1 打开。
    # 同时限制 HTTP/媒体磁盘缓存上限（64MB/16MB），避免 profile 长期膨胀到几百 MB。
    disable_gpu = os.environ.get("ELN_WEBVIEW_GPU") != "1"
    wv_args = profile_cache.webview_args(
        existing=os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""),
        disable_gpu=disable_gpu)
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = wv_args
    log.info("WebView2 启动参数：%s", wv_args)

    port = args.port or free_port()
    serve(port)
    url = f"http://127.0.0.1:{port}"
    log.info("本地服务已起：%s", url)
    threading.Thread(target=watchdog, args=(port,), name="watchdog", daemon=True).start()

    if args.browser:
        open_edge_app(url)
        return 0

    import webview

    sw, sh = screen_size()
    w, h = min(1400, sw - 120), min(900, sh - 140)
    x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2)
    log.info("屏幕 %sx%s，窗口 %sx%s @(%s,%s)", sw, sh, w, h, x, y)

    attempts = 0
    while True:
        window = webview.create_window("ELN 2.0", url, width=w, height=h, x=x, y=y,
                                       min_size=(1000, 640))

        # 诊断白屏：分别记录窗口显示 / 页面加载完成的时间点。
        # 若只有「窗口已显示」而没有「页面已加载」，就是 WebView2 初始化卡住。
        _t0 = time.time()

        def _on_shown():
            log.info("事件 shown：%.1f 秒", time.time() - _t0)

        def _on_loaded():
            log.info("事件 loaded（页面就绪）：%.1f 秒", time.time() - _t0)

        try:
            window.events.shown += _on_shown
            window.events.loaded += _on_loaded
        except Exception:                               # noqa: BLE001
            log.exception("订阅窗口事件失败（不影响启动）")

        def _show(win=window) -> None:
            # 只用纯 Win32  API 置前，不碰 pywebview 的 win.show()/on_top：
            # 那些从子线程走 WinForms.Invoke(同步等待 GUI 线程)，若 WebView2
            # 正在初始化，会和 GUI 线程互等 → 主窗口白屏 + 「未响应」（实测）。
            # 窗口尺寸/位置已在 create_window 设好，无需 move。
            time.sleep(1.5)
            try:
                u = ctypes.windll.user32
                # 实测 WebView2 首次初始化可能要 15 秒（有账户要读 cookie 等），
                # 原 10 秒窗口太短会误报且窗口不置前；放宽到 30 秒。
                for _ in range(60):                    # 最多再等 30 秒窗口出现
                    hwnd = find_window()
                    if hwnd:
                        u.ShowWindow(hwnd, 9)          # SW_RESTORE
                        u.SetForegroundWindow(hwnd)
                        log.info("窗口已显示并置前（hwnd=%s）", hwnd)
                        return
                    time.sleep(0.5)
                log.warning("置前失败：30 秒内没找到主窗口")
            except Exception:                           # noqa: BLE001
                log.exception("显示窗口失败")

        threading.Thread(target=_show, daemon=True).start()
        _patch_download_dialog()
        started = time.time()
        log.info("开始消息循环（第 %s 次）", attempts + 1)
        # 持久化 WebView2 的 cookie：pywebview 默认 private_mode=True，
        # 会在每次导航时 DeleteAllCookies() —— 导致登录 cookie 每次启动都丢，
        # 尽管后端 sessions.json 还留着 15 天会话。固定 profile 目录后 cookie 落盘。
        profile = BASE / "data" / "webview-profile"
        profile.mkdir(parents=True, exist_ok=True)
        # 2026-12-19：按用户确认的「之前方案」——每次启动前自动清纯缓存
        # （保留 Cookie / Local Storage / IndexedDB），配合 --disk-cache-size 上限，
        # profile 稳定在几十 MB 以内；失败不影响启动。
        try:
            _removed, _freed = profile_cache.prepare_webview_profile(profile)
            if _removed:
                log.info("已清 WebView2 缓存 %s 项、释放 %.1f MB（登录态保留）",
                         _removed, _freed / 1048576)
        except Exception:                               # noqa: BLE001
            log.exception("清理 WebView2 缓存失败（忽略，继续启动）")
        webview.start(private_mode=False, storage_path=str(profile))
        lived = time.time() - started
        log.info("窗口关闭，存活 %.1f 秒", lived)

        if lived < 8 and attempts < 1:
            attempts += 1
            log.warning("窗口存活时间过短，判定为异常退出，自动重开一次")
            time.sleep(1.5)
            continue
        if lived < 8:
            log.error("窗口再次异常关闭，放弃重开")
            # 先释放锁再弹窗：模态框没人点也不会占着锁影响下次启动
            release_single_instance()
            try:
                import tkinter as tk
                from tkinter import messagebox

                root = tk.Tk()
                root.withdraw()
                # 20 秒后自动关闭，避免无人值守时进程卡在对话框不退出
                root.after(20000, root.destroy)
                messagebox.showerror(
                    "ELN 2.0 窗口异常关闭",
                    f"窗口连续异常退出。\n日志：{BASE / 'data' / 'app.log'}\n"
                    "可尝试命令行运行 `python backend\\shell.py --browser`。")
                root.destroy()
            except Exception:                           # noqa: BLE001
                pass
        return 0


if __name__ == "__main__":
    try:
        code = main()
        release_single_instance()   # 任何返回路径都放锁，避免僵尸占锁
        raise SystemExit(code)
    except SystemExit:
        release_single_instance()
        raise
    except BaseException:                               # noqa: BLE001
        release_single_instance()
        logger().critical("启动失败\n%s", traceback.format_exc())
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("ELN 2.0 启动失败",
                                 f"日志：{BASE / 'data' / 'app.log'}")
            root.destroy()
        except Exception:                               # noqa: BLE001
            pass
        raise SystemExit(1)
