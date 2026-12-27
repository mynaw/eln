# -*- coding: utf-8 -*-
"""给 ELN 2.0 建唯一启动入口（项目目录 + 桌面各一份）。

    python tools/make_shortcut.py            创建 / 更新
    python tools/make_shortcut.py --remove   删除全部（含历史网页模式遗留）

唯一入口（桌面窗口模式）：
  ELN2.lnk   pythonw + backend/shell.py   桌面 / 项目里的快捷方式（默认双击这个）
  ELN2.cmd   等价的命令行入口，放在项目根（主动双击才会看到控制台）

为什么 .lnk 不直接指向 ELN2.cmd：.cmd 必然经过 cmd.exe，双击时会闪一下黑窗。
.lnk 直接指向 pythonw + shell.py（与 cmd 里那条命令等价），就没有黑窗。
网页模式已收进「设置 → 网页」，不再单独放桌面快捷方式。

.lnk 生成本机的两个坑（务必保留现做法）：
  1. WScript.Shell COM 被安全策略拦，只能用 pylnk3 直接写。
  2. pylnk3.for_file 生成的 .lnk 缺 LinkInfo（flags 无 bit1），本机双击不启动；
     所以克隆已验证的 22_ELN/ELN.lnk 模板（自带完整 LinkInfo/IDList，target
     已是 pythonw.exe），只改 arguments/work_dir/icon/description。不要手工拼
     LinkInfo 字节，offset 会错位（07_TypstGUI 坑）。`Lnk.path` 没有 setter，
     所以 target 就用模板里的 pythonw.exe，别想着改成别的 exe。

解释器必须指向 miniconda 的 pythonw：PATH 里第一个 pythonw 是 WorkBuddy
内置解释器，没有 tkinter / pywebview，直接用它启动会静默失败。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path

import pylnk3

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ICON = ROOT / "assets" / "app.ico"
TEMPLATE = ROOT / "assets" / "ELN.template.lnk"   # 己方模板（原 22_ELN/ELN.lnk 的副本，2026-12-18）
CMD = ROOT / "ELN2.cmd"
CSIDL_DESKTOPDIRECTORY = 0x0010


def desktop_dir() -> Path:
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    if ctypes.windll.shell32.SHGetFolderPathW(
            None, CSIDL_DESKTOPDIRECTORY, None, 0, buf) == 0:
        return Path(buf.value)
    return Path(os.path.expanduser("~")) / "Desktop"


def pythonw() -> str:
    """带 GUI 依赖的解释器：优先 miniconda（有 tkinter/pywebview）。"""
    conda = Path(sys.executable).resolve().parent / "pythonw.exe"
    if conda.is_file():
        return str(conda)
    cand = (sys.executable or "python.exe").replace("python.exe", "pythonw.exe")
    return cand if os.path.isfile(cand) else "pythonw.exe"


def cmd_text() -> str:
    """唯一入口：双击起无控制台的 WebView2 窗口。纯 ASCII + CRLF。"""
    return (
        "@echo off\r\n"
        "rem ELN 2.0 launcher - double click\r\n"
        "setlocal\r\n"
        'set "ROOT=%~dp0"\r\n'
        f'set "PYW={pythonw()}"\r\n'
        'if not exist "%PYW%" set "PYW=pythonw.exe"\r\n'
        'start "" "%PYW%" "%ROOT%backend\\shell.py"\r\n'
    )


def lnk_for_cmd(out: Path) -> None:
    """生成 .lnk：target 是 pythonw.exe（无黑窗），参数指向 shell.py。

    与 ELN2.cmd 执行同一条命令，但不经过 cmd.exe 控制台。

    实测坑（2026-11-25，务必保留现做法）：直接克隆 22_ELN 模板再改字段，
    会把模板的 ExtraData / PropertyStore 一起带过来，改了 arguments 长度后
    Explorer 解析异常 —— ShellExecute 返回 31，双击没反应。
    可靠做法：for_file 生成干净结构（IDList 正确），只把模板的 LinkInfo
    克隆进来补 HasLinkInfo（本机缺它双击不启动）；路径一律用正斜杠。
    这种结构（约 700 B）实测 ShellExecute 返回 42，双击正常。
    """
    script_fwd = (ROOT / "backend" / "shell.py").as_posix()   # 正斜杠，关键
    root_fwd = ROOT.as_posix()
    pylnk3.for_file(
        pythonw(), lnk_name=str(out),
        arguments=f'"{script_fwd}"',
        work_dir=root_fwd,
        icon_file=str(ICON) if ICON.is_file() else None,
        description="ELN 2.0 电子实验记录本",
    )
    if TEMPLATE.is_file():
        # 模板必须干净：不得残留旧项目路径（2026-12-19 审查修复）
        raw_tpl = TEMPLATE.read_bytes()
        if b"22_ELN" in raw_tpl or b"gui.py" in raw_tpl:
            raise SystemExit(f"快捷方式模板 {TEMPLATE} 含旧项目路径，请重新生成干净的模板")
        lnk = pylnk3.parse(str(out))
        li = pylnk3.parse(str(TEMPLATE)).link_info
        li.local_base_path = pythonw()
        li.make_path()
        lnk.link_info = li
        lnk.link_flags["HasLinkInfo"] = True
        lnk.save(str(out))


def make() -> None:
    script = ROOT / "backend" / "shell.py"
    if not script.is_file():
        print(f"跳过：{script} 不存在")
        return

    # 1) 唯一入口 CMD，只在项目根放一份
    CMD.write_bytes(cmd_text().encode("ascii", errors="replace"))
    print(f"已建 {CMD}  →  pythonw + shell.py（项目根目录，%~dp0 相对路径）")

    # 2) 快捷方式：项目根 + 桌面各一份，直接指向 pythonw + shell.py（无黑窗）
    for path in (ROOT / "ELN2.lnk", desktop_dir() / "ELN2.lnk"):
        lnk_for_cmd(path)
        chk = pylnk3.parse(str(path))
        raw = path.read_bytes()
        flags = int.from_bytes(raw[0x14:0x18], "little")
        print(f"已建 {path}  →  {chk.path} {chk.arguments}  "
              f"(flags={hex(flags)}, LinkInfo={'有' if flags & 2 else '无'})")


def _is_ours_file(path: Path) -> bool:
    try:
        body = path.read_bytes().decode("ascii", errors="ignore")
    except OSError:
        return False
    return ("ELN 2.0" in body and "shell.py" in body) or ("ELN 2.0" in body and "web.py" in body)


def _is_ours_lnk(path: Path) -> bool:
    try:
        old = pylnk3.parse(str(path))
    except Exception:                               # noqa: BLE001
        return False
    target = str(old.path or "")
    return "ELN2.cmd" in target or "shell.py" in target or "web.py" in target


def remove() -> None:
    """清掉全部启动器（含历史网页模式遗留），供重建用。"""
    for d in (ROOT, desktop_dir()):
        for name in ("ELN2.cmd", "ELN2.lnk", "ELN2-网页.cmd"):
            path = d / name
            if not path.exists():
                continue
            ours = _is_ours_lnk(path) if name.endswith(".lnk") else _is_ours_file(path)
            if not ours:
                print(f"跳过：{path} 不是本项目启动器")
                continue
            path.unlink()
            print(f"已删 {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--remove", action="store_true")
    args = ap.parse_args()
    if args.remove:
        remove()
    else:
        make()
