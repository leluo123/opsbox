# -*- coding: utf-8 -*-
"""opsbox · 启动提权：默认尝试以管理员身份重启；用户拒绝 UAC / 提不起来 → 回退普通模式继续跑。

用法（入口脚本里）：
    from opsbox import elevate
    if elevate.try_elevate():   # 管理员进程已经起来了 → 自己退出
        sys.exit(0)
    ... 正常启动（普通权限）
环境变量 OPSBOX_NO_ELEVATE=1 或命令行 --no-admin 可跳过提权（脚本 / 自动化用）。
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys

SW_SHOWNORMAL = 1


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _runas(exe: str, params: str, cwd: str) -> int:
    """ShellExecuteW(..., 'runas') 拉起管理员进程。返回值 > 32 才算成功（<=32 是错误码）"""
    try:
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params or None, cwd, SW_SHOWNORMAL)
        return int(rc)
    except Exception:  # noqa: BLE001
        return 0


def try_elevate(argv=None, quiet: bool = False) -> bool:
    """返回 True = 已把管理员进程拉起来了，当前进程应该退出。
    返回 False = 本来就是管理员 / 被禁用 / 用户拒绝 UAC / 拉起失败 → 普通模式继续用。"""
    if is_admin():
        return False
    if os.environ.get("OPSBOX_NO_ELEVATE") == "1" or os.environ.get("OPSBOX_ELEVATED") == "1":
        return False
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--no-admin" in argv or "--elevated" in argv:
        return False

    exe = sys.executable
    if getattr(sys, "frozen", False):
        params = subprocess.list2cmdline(argv)          # 打包后：exe 自己 + 原参数
    else:
        params = subprocess.list2cmdline([os.path.abspath(sys.argv[0])] + argv)
    rc = _runas(exe, params, os.getcwd())
    if rc > 32:
        return True
    if not quiet:
        try:
            sys.stderr.write("[opsbox] 未取得管理员权限（ShellExecute=%s），已回退为普通模式\n" % rc)
        except Exception:  # noqa: BLE001
            pass
    return False
