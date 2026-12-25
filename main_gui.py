# -*- coding: utf-8 -*-
"""opsbox-gui 打包入口：python -m PyInstaller --noconsole main_gui.py

启动时默认尝试以管理员身份重启（UAC）；用户拒绝或拉不起来 → 回退普通模式继续。
（OPSBOX_NO_ELEVATE=1 或 --no-admin 可跳过提权）
"""

import sys

from opsbox.gui.app import main

if __name__ == "__main__":
    from opsbox import elevate

    if "--no-admin" in sys.argv:
        sys.argv.remove("--no-admin")
    if elevate.try_elevate():
        sys.exit(0)
    sys.exit(main())
