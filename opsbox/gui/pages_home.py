# -*- coding: utf-8 -*-
"""opsbox GUI：主页（设备详情 / 版本号 / 配置 / 硬盘寿命 / 存储剩余）"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import hardware
from ..util import human_size
from . import widgets as W
from .pages_core import BasePage


class HomePage(BasePage):
    title = "主页"

    def __init__(self, app):
        super().__init__(app)
        self.data = None

        head = ttk.Frame(self)
        head.pack(fill="x")
        ttk.Label(head, text="设备总览", style="H1.TLabel").pack(side="left")
        self.badge = ttk.Label(head, text="", style="Muted.TLabel")
        self.badge.pack(side="left", padx=12)
        ttk.Button(head, text="刷新", style="Accent.TButton", command=self.refresh).pack(side="right")
        ttk.Button(head, text="复制信息", command=self.copy_info).pack(side="right", padx=6)
        ttk.Button(head, text="发给 AI 分析", command=self.to_ai).pack(side="right")

        # ---- 卡片：设备 / 系统 / 配置
        grid = ttk.Frame(self)
        grid.pack(fill="x", pady=(10, 0))
        self.cards = {}
        specs = [
            ("model", "设备型号"), ("os", "操作系统"), ("ver", "版本号"), ("host", "主机名"),
            ("cpu", "处理器"), ("mem", "内存"), ("gpu", "显卡"), ("uptime", "上次启动"),
        ]
        for i, (key, label) in enumerate(specs):
            frame, value = W.card(grid, label, "…")
            frame.grid(row=i // 4, column=i % 4, sticky="nsew", padx=5, pady=5)
            self.cards[key] = value
        for c in range(4):
            grid.columnconfigure(c, weight=1)

        # ---- 硬盘健康
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(12, 2))
        ttk.Label(row, text="硬盘健康 / 寿命", style="H1.TLabel").pack(side="left")
        self.disk_hint = ttk.Label(row, text="", style="Muted.TLabel")
        self.disk_hint.pack(side="left", padx=10)

        frame, self.disk_tree = W.make_tree(self, [
            ("name", "型号", 220, "w"), ("size", "容量", 90, "e"), ("media", "类型", 70, "w"),
            ("health", "健康状态", 90, "w"), ("life", "寿命", 90, "w"),
            ("temp", "温度", 70, "e"), ("poh", "通电时长", 90, "e"),
        ], height=3)
        frame.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="以管理员身份重启（读硬盘寿命）", command=self.relaunch_admin).pack(side="right")

        # ---- 存储
        ttk.Label(self, text="存储剩余", style="H1.TLabel").pack(anchor="w", pady=(14, 4))
        self.vol_frame = ttk.Frame(self)
        self.vol_frame.pack(fill="x")

        self.loaded = False

    # -------------------------------------------------- 数据
    def on_show(self):
        if not self.loaded:
            self.refresh()

    def refresh(self):
        self.app.set_status("正在采集设备信息（型号 / 配置 / 硬盘健康）…")
        W.run_bg(self, hardware.collect, self.render,
                 lambda e: self.app.set_status("采集失败: %s" % e))

    def render(self, info):
        self.data = info
        self.loaded = True
        cards = self.cards

        def clip(text, n):
            text = str(text)
            return text if len(text) <= n else text[: n - 1] + "…"

        cards["model"].configure(text=clip(("%s %s" % (info.get("manufacturer", ""), info.get("model", ""))).strip(), 22) or "未知")
        cards["os"].configure(text=clip((info.get("os_caption") or "").replace("Microsoft ", ""), 20))
        cards["ver"].configure(text="Build %s" % (info.get("os_build_full") or info.get("os_build") or "?"))
        cards["host"].configure(text=clip(info.get("hostname", "-"), 18))
        cpu_name = (info.get("cpu_name") or "").replace("(R)", "").replace("(TM)", "").replace("CPU", "").strip()
        cards["cpu"].configure(text=clip("%s · %s核%s线程" % (cpu_name, info.get("cpu_cores", "?"), info.get("cpu_threads", "?")), 26))
        mods = info.get("mem_modules") or []
        mem_txt = "%s" % human_size(info.get("mem_total", 0))
        if mods:
            mem_txt += " · %d条 %sMHz" % (len(mods), mods[0].get("speed") or "?")
        cards["mem"].configure(text=mem_txt)
        gpus = info.get("gpus") or []
        cards["gpu"].configure(text=clip(gpus[0] if gpus else "无独显", 26))
        cards["uptime"].configure(text=info.get("boot_time", "-"))
        self.badge.configure(text="采集于 %s" % info.get("collected_at", ""))
        self.app.ai_context = hardware.summary_text(info)

        # 硬盘表
        self.disk_tree.delete(*self.disk_tree.get_children())
        missing_life = False
        for d in info.get("disks", []):
            life = d.get("life")
            if life is None:
                missing_life = True
                life_txt = "需管理员"
            else:
                life_txt = "%d%%" % life
            self.disk_tree.insert("", "end", values=(
                d.get("name", ""), human_size(d.get("size", 0)), d.get("media") or d.get("bus") or "-",
                d.get("health") or "-", life_txt,
                ("%s°C" % d["temp"]) if d.get("temp") else "-",
                ("%d h" % d["power_on_hours"]) if d.get("power_on_hours") else "-",
            ))
        self.disk_hint.configure(
            text="（寿命/温度需以管理员身份运行 opsbox 才能读取；当前仅显示健康状态）" if missing_life else "")

        # 存储
        for w in self.vol_frame.winfo_children():
            w.destroy()
        for v in info.get("volumes", []):
            row = ttk.Frame(self.vol_frame)
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=v["mount"], width=5).pack(side="left")
            pb = ttk.Progressbar(row, maximum=100, value=v["percent"], style="Horizontal.TProgressbar")
            pb.pack(side="left", fill="x", expand=True, padx=8)
            ttk.Label(row, text="%.1f%% 已用 · 剩余 %s / 共 %s" % (
                v["percent"], human_size(v["free"]), human_size(v["total"]))).pack(side="left")
        self.app.set_status("设备信息已刷新")

    # -------------------------------------------------- 按钮
    def relaunch_admin(self):
        """以管理员身份重启自己（读取 S.M.A.R.T. 硬盘寿命需要管理员权限）"""
        import ctypes
        import subprocess
        import sys
        from tkinter import messagebox

        try:
            exe = sys.executable
            args = subprocess.list2cmdline(sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv)
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1)
            if rc > 32:
                self.app.destroy()
            else:
                messagebox.showinfo("已取消", "没有获得管理员权限")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("失败", str(exc))

    def copy_info(self):
        if not self.data:
            return
        text = hardware.summary_text(self.data)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.app.set_status("设备信息已复制到剪贴板")

    def to_ai(self):
        if not self.data:
            return
        self.app.ask_ai_with(hardware.summary_text(self.data))
