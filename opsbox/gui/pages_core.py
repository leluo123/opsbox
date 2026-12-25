# -*- coding: utf-8 -*-
"""opsbox GUI：核心页面（总览 / 命令执行 / 文件 / 扫描）"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .. import cleanup, scanners, shellrun, startup, sysinfo
from ..util import decode_bytes, fmt_time, human_seconds, human_size
from . import widgets as W


class BasePage(ttk.Frame):
    title = "页面"

    def __init__(self, app):
        super().__init__(app.container, padding=16)
        self.app = app

    def on_show(self):
        pass


# ================================================================== 总览
class DashboardPage(BasePage):
    title = "总览"

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="系统概览", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="opsbox 运维工具箱 · 本机状态一览", style="Muted.TLabel").pack(anchor="w", pady=(2, 10))

        grid = ttk.Frame(self)
        grid.pack(fill="x")
        self.cards = {}
        specs = [("host", "主机名"), ("os", "操作系统"), ("cpu", "CPU"),
                 ("mem", "内存"), ("disk", "C 盘"), ("uptime", "运行时间")]
        for i, (key, label) in enumerate(specs):
            frame, value = W.card(grid, label, "…")
            frame.grid(row=i // 3, column=i % 3, sticky="nsew", padx=6, pady=6)
            self.cards[key] = value
        for c in range(3):
            grid.columnconfigure(c, weight=1)

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(8, 4))
        self.progress = ttk.Progressbar(bar, maximum=100, mode="determinate", style="Horizontal.TProgressbar")
        self.progress.pack(side="left", fill="x", expand=True)
        self.disk_label = ttk.Label(bar, text="", style="Muted.TLabel")
        self.disk_label.pack(side="left", padx=10)

        btns = ttk.Frame(self)
        btns.pack(fill="x", pady=8)
        ttk.Button(btns, text="刷新", style="Accent.TButton", command=self.refresh).pack(side="left")
        ttk.Button(btns, text="一键体检", command=self.checkup).pack(side="left", padx=8)
        ttk.Button(btns, text="把体检结果发给 AI 分析", command=self.send_to_ai).pack(side="left")
        ttk.Button(btns, text="打开 C 盘清理", command=lambda: self.app.show_page("clean")).pack(side="right")

        ttk.Label(self, text="体检结果", style="Muted.TLabel").pack(anchor="w", pady=(8, 2))
        frame, self.out = W.scrolled_text(self, height=14)
        frame.pack(fill="both", expand=True)
        self.last_report = ""

    def on_show(self):
        if self.cards["host"].cget("text") == "…":
            self.refresh()

    def refresh(self):
        self.app.set_status("正在读取系统信息…")
        W.run_bg(self, sysinfo.collect_sysinfo, self.render,
                 lambda e: self.app.set_status("读取失败: %s" % e))

    def render(self, data):
        self.cards["host"].configure(text=str(data.get("hostname", "-")))
        os_name = str(data.get("os", "-")).replace("Windows-", "Windows ")
        self.cards["os"].configure(text=os_name if len(os_name) < 24 else os_name[:22] + "…")
        self.cards["cpu"].configure(text="%s 核 · %s%%" % (data.get("cpu_count", "-"), data.get("cpu_percent", "-")))
        if "mem_total" in data:
            self.cards["mem"].configure(text="%s / %s (%s%%)" % (
                human_size(data.get("mem_used", 0)), human_size(data["mem_total"]), data.get("mem_percent", 0)))
        disks = data.get("disks") or []
        cdisk = next((d for d in disks if str(d.get("mountpoint", "")).upper().startswith("C:")), None)
        if cdisk:
            self.progress["value"] = cdisk["percent"]
            self.disk_label.configure(text="%s / %s 已用（%.0f%%）· 可用 %s" % (
                human_size(cdisk["used"]), human_size(cdisk["total"]), cdisk["percent"], human_size(cdisk["free"])))
            self.cards["disk"].configure(text="%.0f%% 已用 · 可用 %s" % (cdisk["percent"], human_size(cdisk["free"])))
        self.cards["uptime"].configure(text=str(data.get("uptime", "-")))
        self.app.set_status("就绪")

    # -------------------------------------------------- 一键体检
    def checkup(self):
        self.app.set_status("体检中：采集系统信息 + 扫描可清理项 + 启动项…")
        W.set_text(self.out, "正在体检，请稍候…")

        def job():
            info = sysinfo.collect_sysinfo()
            cats = cleanup.scan()
            items = startup.list_items()
            return info, cats, items

        W.run_bg(self, job, self.show_checkup, lambda e: self.app.set_status("体检失败: %s" % e))

    def show_checkup(self, result):
        info, cats, items = result
        lines = []
        lines.append("== 系统 ==")
        lines.append("主机: %s | 系统: %s" % (info.get("hostname"), info.get("os")))
        lines.append("CPU: %s 核  当前占用 %s%%" % (info.get("cpu_count"), info.get("cpu_percent")))
        if "mem_total" in info:
            lines.append("内存: %s / %s (%.1f%%)" % (human_size(info["mem_used"]), human_size(info["mem_total"]),
                                                   info.get("mem_percent", 0)))
        for d in info.get("disks", []):
            lines.append("磁盘 %s: %s / %s (%.0f%%)" % (d["mountpoint"], human_size(d["used"]),
                                                     human_size(d["total"]), d["percent"]))
        lines.append("运行时间: %s" % info.get("uptime"))
        lines.append("")
        lines.append("== 可清理项 TOP ==")
        total = 0
        for c in sorted(cats, key=lambda x: x["bytes"], reverse=True)[:10]:
            if c["bytes"] <= 0:
                continue
            total += c["bytes"]
            lines.append("  %-28s %10s  (%d 个文件, %s)" % (c["name"], human_size(c["bytes"]), c["files"],
                                                          "安全" if c["safe"] else "谨慎"))
        lines.append("  合计可清理: %s" % human_size(total))
        lines.append("")
        lines.append("== 启动项 ==")
        enabled = [i for i in items if i["enabled"]]
        lines.append("共 %d 项，其中启用 %d 项" % (len(items), len(enabled)))
        for i in enabled[:12]:
            lines.append("  - %s  ->  %s" % (i["name"], (i["command"] or "")[:80]))
        self.last_report = "\n".join(lines)
        W.set_text(self.out, self.last_report)
        self.app.ai_context = self.last_report
        self.app.set_status("体检完成")

    def send_to_ai(self):
        if not self.last_report:
            messagebox.showinfo("提示", "请先点「一键体检」")
            return
        self.app.ask_ai_with(self.last_report)


# ================================================================== 命令执行
class ExecPage(BasePage):
    title = "命令执行"

    QUICK = [
        ("ipconfig /all", "cmd"),
        ("systeminfo", "cmd"),
        ("tasklist", "cmd"),
        ("netstat -ano | findstr LISTENING", "cmd"),
        ("Get-Process | Sort-Object CPU -Descending | Select-Object -First 15", "ps"),
        ("Get-Service | Where-Object Status -eq 'Running' | Select-Object -First 20 Name,DisplayName", "ps"),
    ]

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="命令执行", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="cmd / PowerShell 直接执行，输出实时回显", style="Muted.TLabel").pack(anchor="w", pady=(2, 10))

        top = ttk.Frame(self)
        top.pack(fill="x")
        self.mode = tk.StringVar(value="cmd")
        ttk.Radiobutton(top, text="cmd", variable=self.mode, value="cmd").pack(side="left")
        ttk.Radiobutton(top, text="PowerShell", variable=self.mode, value="ps").pack(side="left", padx=(10, 16))
        ttk.Label(top, text="超时(秒)", style="Muted.TLabel").pack(side="left")
        self.timeout = ttk.Entry(top, width=6)
        self.timeout.insert(0, "0")
        self.timeout.pack(side="left", padx=(4, 12))
        ttk.Button(top, text="运行 (Ctrl+Enter)", style="Accent.TButton", command=self.run).pack(side="right")

        frame, self.input = W.scrolled_text(self, height=4, readonly=False)
        frame.pack(fill="x", pady=8)
        self.input.insert("1.0", "ipconfig /all")

        quick = ttk.Frame(self)
        quick.pack(fill="x", pady=(0, 8))
        ttk.Label(quick, text="常用:", style="Muted.TLabel").pack(side="left")
        for text, mode in self.QUICK[:3]:
            ttk.Button(quick, text=text, command=lambda t=text, m=mode: self.fill(t, m)).pack(side="left", padx=3)
        ttk.Button(quick, text="更多…", command=self.show_more).pack(side="left", padx=3)

        ttk.Label(self, text="输出", style="Muted.TLabel").pack(anchor="w")
        frame, self.output = W.scrolled_text(self, height=20)
        frame.pack(fill="both", expand=True, pady=(2, 0))

        self.input.bind("<Control-Return>", lambda e: self.run())
        self.history = []

    def fill(self, text, mode):
        self.mode.set(mode)
        self.input.delete("1.0", "end")
        self.input.insert("1.0", text)

    def show_more(self):
        menu = tk.Menu(self, tearoff=0)
        for text, mode in self.QUICK:
            menu.add_command(label="[%s] %s" % (mode, text[:60]), command=lambda t=text, m=mode: self.fill(t, m))
        menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    def run(self):
        cmd = self.input.get("1.0", "end").strip()
        if not cmd:
            return
        try:
            timeout = float(self.timeout.get() or 0)
        except ValueError:
            timeout = 0.0
        mode = self.mode.get()
        self.history.append((mode, cmd))
        self.app.set_status("执行中…")
        W.set_text(self.output, "$ %s\n(执行中…)" % cmd)

        def job():
            if mode == "cmd":
                return shellrun.run_cmd(cmd, timeout=timeout)
            return shellrun.run_ps(cmd, timeout=timeout)

        W.run_bg(self, job, lambda r: self.show_output(cmd, r),
                 lambda e: self.app.set_status("执行失败: %s" % e))

    def show_output(self, cmd, result):
        rc, out, elapsed = result
        body = "$ %s\n%s\n[exit=%d] 用时 %.2fs" % (cmd, out.rstrip(), rc, elapsed)
        W.set_text(self.output, body)
        self.app.ai_context = body
        self.app.set_status("执行完成 (exit=%d)" % rc)


# ================================================================== 文件
class FilePage(BasePage):
    title = "文件"

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="文件读写", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="打开文本文件直接编辑并保存（UTF-8 / GBK 自动识别）", style="Muted.TLabel").pack(anchor="w", pady=(2, 10))

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        self.path = ttk.Entry(bar)
        self.path.pack(side="left", fill="x", expand=True)
        ttk.Button(bar, text="打开", style="Accent.TButton", command=self.open_dialog).pack(side="left", padx=6)
        ttk.Button(bar, text="保存", command=self.save).pack(side="left")
        ttk.Button(bar, text="另存为…", command=self.save_as).pack(side="left", padx=6)
        ttk.Button(bar, text="刷新", command=self.reload).pack(side="left")

        info = ttk.Frame(self)
        info.pack(fill="x", pady=(6, 0))
        self.info = ttk.Label(info, text="未打开文件", style="Muted.TLabel")
        self.info.pack(side="left")

        frame, self.text = W.scrolled_text(self, height=24, readonly=False)
        frame.pack(fill="both", expand=True, pady=8)
        self.current = None

    def open_dialog(self):
        path = filedialog.askopenfilename(title="选择文件")
        if path:
            self.load(path)

    def reload(self):
        if self.current:
            self.load(self.current)

    def load(self, path):
        try:
            with open(path, "rb") as fh:
                raw = fh.read(4 * 1024 * 1024)
            text = decode_bytes(raw)
        except OSError as exc:
            messagebox.showerror("打开失败", str(exc))
            return
        self.current = path
        self.path.delete(0, "end")
        self.path.insert(0, path)
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.info.configure(text="%s · %s · %d 行" % (path, human_size(os.path.getsize(path)),
                                                     text.count("\n") + 1))
        self.app.set_status("已打开 %s" % path)

    def save(self):
        if not self.current:
            return self.save_as()
        try:
            data = self.text.get("1.0", "end-1c")
            with open(self.current, "w", encoding="utf-8", newline="") as fh:
                fh.write(data)
        except OSError as exc:
            messagebox.showerror("保存失败", str(exc))
            return
        self.app.set_status("已保存 %s" % self.current)

    def save_as(self):
        path = filedialog.asksaveasfilename(title="另存为")
        if not path:
            return
        self.current = path
        self.path.delete(0, "end")
        self.path.insert(0, path)
        self.save()


# ================================================================== 扫描
class ScanPage(BasePage):
    title = "扫描"

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="扫描", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="端口扫描 · 本机端口占用 · 网段存活探测", style="Muted.TLabel").pack(anchor="w", pady=(2, 8))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self._build_port_tab(nb)
        self._build_local_tab(nb)
        self._build_discover_tab(nb)

    # ---------------- 端口扫描
    def _build_port_tab(self, nb):
        tab = ttk.Frame(nb, padding=12)
        nb.add(tab, text="  端口扫描  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="目标").pack(side="left")
        self.target = ttk.Entry(bar, width=24)
        self.target.insert(0, "127.0.0.1")
        self.target.pack(side="left", padx=(4, 10))
        self.target.bind("<Return>", lambda e: self.do_scan())
        ttk.Label(bar, text="端口").pack(side="left")
        self.ports = ttk.Entry(bar, width=18)
        self.ports.insert(0, "1-1024")
        self.ports.pack(side="left", padx=(4, 10))
        ttk.Label(bar, text="超时").pack(side="left")
        self.stimeout = ttk.Entry(bar, width=5)
        self.stimeout.insert(0, "1.0")
        self.stimeout.pack(side="left", padx=(4, 10))
        ttk.Label(bar, text="线程").pack(side="left")
        self.threads = ttk.Entry(bar, width=6)
        self.threads.insert(0, "256")
        self.threads.pack(side="left", padx=(4, 10))
        self.banner = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="抓 Banner", variable=self.banner).pack(side="left")
        ttk.Button(bar, text="开始扫描", style="Accent.TButton", command=self.do_scan).pack(side="right")

        frame, self.scan_tree = W.make_tree(tab, [
            ("host", "主机", 140, "w"), ("port", "端口", 70, "e"),
            ("svc", "服务(推断)", 110, "w"), ("banner", "Banner", 420, "w")])
        frame.pack(fill="both", expand=True, pady=10)
        self.scan_status = ttk.Label(tab, text="就绪", style="Muted.TLabel")
        self.scan_status.pack(anchor="w")

    def do_scan(self):
        target = self.target.get().strip()
        ports = self.ports.get().strip() or "1-1024"
        try:
            timeout = float(self.stimeout.get() or 1.0)
            threads = int(self.threads.get() or 256)
        except ValueError:
            messagebox.showerror("参数错误", "超时/线程需要是数字")
            return
        self.scan_tree.delete(*self.scan_tree.get_children())
        self.scan_status.configure(text="扫描中…")
        self.app.set_status("端口扫描中：%s %s" % (target, ports))

        def job():
            return scanners.scan_hosts(target, ports, timeout=timeout, threads=threads,
                                       banner=self.banner.get())

        W.run_bg(self, job, self.show_scan, lambda e: self.scan_status.configure(text="失败: %s" % e))

    def show_scan(self, res):
        for r in res["open"]:
            self.scan_tree.insert("", "end", values=(r["host"], r["port"], r["service"] or "-", r["banner"] or "-"))
        self.scan_status.configure(text="%d 个主机 · %d 个端口 · %d 次探测 · 发现 %d 个开放端口 · 用时 %.1fs" % (
            len(res["hosts"]), res["ports_scanned"], res["attempts"], len(res["open"]), res["elapsed"]))
        self.app.set_status("扫描完成")
        self.app.ai_context = "端口扫描 %s（%s）：开放 %d 个 -> %s" % (
            res["target"], res["ports"], len(res["open"]),
            ", ".join("%s:%s" % (r["host"], r["port"]) for r in res["open"][:30]))

    # ---------------- 本机端口
    def _build_local_tab(self, nb):
        tab = ttk.Frame(nb, padding=12)
        nb.add(tab, text="  本机端口占用  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.only_listen = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="只看监听中的端口", variable=self.only_listen).pack(side="left")
        ttk.Button(bar, text="刷新", style="Accent.TButton", command=self.load_local).pack(side="right")

        frame, self.local_tree = W.make_tree(tab, [
            ("proto", "协议", 60, "w"), ("ip", "本地地址", 160, "w"), ("port", "端口", 70, "e"),
            ("status", "状态", 90, "w"), ("pid", "PID", 70, "e"), ("proc", "进程", 180, "w")])
        frame.pack(fill="both", expand=True, pady=10)
        self.local_status = ttk.Label(tab, text="点击刷新", style="Muted.TLabel")
        self.local_status.pack(anchor="w")

    def load_local(self):
        self.local_status.configure(text="读取中…")

        def job():
            rows = scanners._local_connections()
            if self.only_listen.get():
                rows = [r for r in rows if r["status"].upper().startswith("LISTEN") or r["proto"] == "UDP"]
            rows.sort(key=lambda r: r["local_port"])
            return rows

        W.run_bg(self, job, self.show_local)

    def show_local(self, rows):
        self.local_tree.delete(*self.local_tree.get_children())
        for r in rows:
            self.local_tree.insert("", "end", values=(r["proto"], r["local_ip"], r["local_port"], r["status"],
                                                      r["pid"], r["process"]))
        self.local_status.configure(text="共 %d 条连接" % len(rows))

    # ---------------- 网段发现
    def _build_discover_tab(self, nb):
        tab = ttk.Frame(nb, padding=12)
        nb.add(tab, text="  网段发现  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="CIDR").pack(side="left")
        self.cidr = ttk.Entry(bar, width=24)
        self.cidr.insert(0, "192.168.1.0/24")
        self.cidr.pack(side="left", padx=(4, 10))
        self.cidr.bind("<Return>", lambda e: self.do_discover())
        ttk.Button(bar, text="开始探测", style="Accent.TButton", command=self.do_discover).pack(side="right")
        frame, self.disc_tree = W.make_tree(tab, [
            ("ip", "存活主机", 200, "w"), ("rtt", "状态", 120, "w")])
        frame.pack(fill="both", expand=True, pady=10)
        self.disc_status = ttk.Label(tab, text="就绪", style="Muted.TLabel")
        self.disc_status.pack(anchor="w")

    def do_discover(self):
        cidr = self.cidr.get().strip()
        self.disc_status.configure(text="探测中…")

        def job():
            hosts = scanners.expand_targets(cidr, 1024)
            alive = []
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=128) as pool:
                for host, ok in zip(hosts, pool.map(scanners.ping_once, hosts)):
                    if ok:
                        alive.append(host)
            return hosts, alive

        W.run_bg(self, job, self.show_discover, lambda e: self.disc_status.configure(text="失败: %s" % e))

    def show_discover(self, res):
        hosts, alive = res
        self.disc_tree.delete(*self.disc_tree.get_children())
        for h in alive:
            self.disc_tree.insert("", "end", values=(h, "存活"))
        self.disc_status.configure(text="扫描 %d 个地址，存活 %d 台" % (len(hosts), len(alive)))
