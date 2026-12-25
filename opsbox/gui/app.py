# -*- coding: utf-8 -*-
"""opsbox GUI 主窗口：侧边导航 + 页面容器 + 状态栏"""
from __future__ import annotations

import ctypes
import os
import sys
import tkinter as tk
from tkinter import ttk

from ..util import VERSION
from . import widgets as W
from .pages_ai import AiPage
from .pages_core import ExecPage, ScanPage
from .pages_files import FilesPage
from .pages_home import HomePage
from .pages_integrations import IntegrationsPage
from .pages_net import NetworkPage
from .pages_tools import StartupPage

NAV = [
    ("home", "主页", HomePage),
    ("network", "网络", NetworkPage),
    ("files", "文件管理", FilesPage),
    ("exec", "命令执行", ExecPage),
    ("scan", "端口扫描", ScanPage),
    ("startup", "启动项", StartupPage),
    ("integrations", "集成工具", IntegrationsPage),
    ("ai", "AI 助手", AiPage),
]


class OpsBoxApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("opsbox 运维工具箱 v%s" % VERSION)
        self.geometry("1260x830")
        self.minsize(1100, 700)
        W.apply_theme(self)
        self.ai_context = ""
        self._set_icon()
        self._build_layout()
        self._build_pages()
        self.show_page("home")

    # ---------------- 图标
    def _set_icon(self):
        try:
            base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.argv[0])))
            ico = os.path.join(base, "opsbox.ico")
            if os.path.exists(ico):
                self.iconbitmap(ico)
        except Exception:
            pass

    # ---------------- 布局
    def _build_layout(self):
        self.sidebar = tk.Frame(self, bg=W.PANEL, width=170)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        tk.Label(self.sidebar, text="opsbox", bg=W.PANEL, fg=W.ACCENT,
                 font=("Microsoft YaHei UI", 18, "bold")).pack(anchor="w", padx=16, pady=(18, 0))
        tk.Label(self.sidebar, text="Windows 运维工具箱", bg=W.PANEL, fg=W.MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=16, pady=(0, 16))

        self.nav_buttons = {}
        for key, label, _cls in NAV:
            btn = tk.Button(self.sidebar, text=label, anchor="w", padx=16, pady=9, bd=0,
                            relief="flat", bg=W.PANEL, fg=W.FG, activebackground=W.PANEL2,
                            activeforeground=W.ACCENT, highlightthickness=0, cursor="hand2",
                            font=("Microsoft YaHei UI", 10),
                            command=lambda k=key: self.show_page(k))
            btn.pack(fill="x")
            self.nav_buttons[key] = btn

        tk.Label(self.sidebar, text="v%s\nMIT License" % VERSION, bg=W.PANEL, fg="#4a5563",
                 font=("Microsoft YaHei UI", 8), justify="left").pack(side="bottom", anchor="w", padx=16, pady=12)

        self.main = ttk.Frame(self)
        self.main.pack(side="left", fill="both", expand=True)

        self.status = tk.Label(self.main, text="就绪", anchor="w", bg=W.PANEL, fg=W.MUTED,
                               padx=14, pady=5, font=("Microsoft YaHei UI", 9))
        self.status.pack(side="bottom", fill="x")

        self.container = ttk.Frame(self.main)
        self.container.pack(fill="both", expand=True)

    def _build_pages(self):
        self.pages = {}
        for key, _label, cls in NAV:
            self.pages[key] = cls(self)
        self.current = None

    # ---------------- 导航
    def show_page(self, key):
        if key not in self.pages or self.current == key:
            return
        if self.current:
            self.pages[self.current].pack_forget()
        page = self.pages[key]
        page.pack(fill="both", expand=True)
        self.current = key
        for k, btn in self.nav_buttons.items():
            btn.configure(bg=W.PANEL2 if k == key else W.PANEL,
                          fg=W.ACCENT if k == key else W.FG)
        try:
            page.on_show()
        except Exception as exc:  # noqa: BLE001
            self.set_status("页面加载出错: %s" % exc)

    def set_status(self, text):
        try:
            self.status.configure(text=text)
        except Exception:
            pass

    def ask_ai_with(self, text):
        """其它页面把数据丢给 AI 助手分析"""
        self.show_page("ai")
        page = self.pages["ai"]
        page.ask("下面是 opsbox 的体检/巡检结果，请分析并给出建议：\n\n" + text)


def main():
    # --noconsole 打包时没有控制台，sys.stdout/stderr 为 None，兜底成空设备，避免 print 崩溃
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    app = OpsBoxApp()
    app.mainloop()
    return 0
