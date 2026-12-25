# -*- coding: utf-8 -*-
"""PyInstaller 打包入口：python -m PyInstaller ... main.py

启动时默认尝试以管理员身份重启（UAC）；用户拒绝或拉不起来 → 回退普通模式继续。
（OPSBOX_NO_ELEVATE=1 或 --no-admin 可跳过提权）
"""

import sys

from opsbox.cli import main

if __name__ == "__main__":
    from opsbox import elevate

    argv = sys.argv[1:]
    if argv and argv[0] in ("--no-admin", "--elevated"):
        sys.argv.remove(argv[0])
        argv = sys.argv[1:]
    # 只在这些情况下自动提权：双击（无参数）或 gui 子命令 —— 否则命令行用法会满屏 UAC
    if (not argv or argv[0] in ("gui", "ui", "app")) and elevate.try_elevate(argv):
        sys.exit(0)
    sys.exit(main())
