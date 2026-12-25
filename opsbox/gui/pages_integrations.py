# -*- coding: utf-8 -*-
"""opsbox GUI · 集成工具页：把 GitHub 高星开源运维工具接进来

5 个标签：
  工具清单        11 个高星工具（ripgrep / fd / glances / winget / fastfetch / osquery / RustScan / duf / nmap / dust / iperf3）检测 + 一键 winget 安装
  软件升级        winget upgrade 清单 → 升级选中 / 全部升级
  osquery 查询    预设 SQL（端口/进程/启动项/软件/用户/连接/服务/计划任务…）→ 表格
  nmap 服务识别   nmap -sV：端口 → 服务名 + 版本
  iperf3 测速     吞吐测速（下拉选公共 iperf3 服务器）
"""
from __future__ import annotations

import webbrowser
from tkinter import messagebox, ttk

from .. import integrations as IG
from . import widgets as W
from .pages_core import BasePage


def _text_table(rows, max_rows=120, max_cols=7):
    """把 [{k:v}] 或 [[...]] 排成纯文本表"""
    if not rows:
        return "(无数据)"
    if isinstance(rows[0], dict):
        cols = list(rows[0].keys())[:max_cols]
        lines = [" | ".join(cols), "-" * 60]
        for r in rows[:max_rows]:
            lines.append(" | ".join(str(r.get(c, ""))[:40] for c in cols))
    else:
        lines = [" | ".join(str(x)[:40] for x in r[:max_cols]) for r in rows[:max_rows]]
    if len(rows) > max_rows:
        lines.append("… 共 %d 行，只显示前 %d 行" % (len(rows), max_rows))
    return "\n".join(lines)


class IntegrationsPage(BasePage):
    title = "集成工具"

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="集成工具", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="GitHub 高星开源运维工具：检测 → 一键 winget 安装 → 直接调用（winget / osquery / nmap / iperf3 / glances …）",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 6))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.nb = nb
        self.detected = {}
        self.tool_rows = {}
        self.wg_rows = {}
        self._tab_tools(nb)
        self._tab_winget(nb)
        self._tab_osq(nb)
        self._tab_nmap(nb)
        self._tab_iperf(nb)

    # ============================================================ 工具清单
    def _tab_tools(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  工具清单  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.tools_summary = ttk.Label(bar, text="点「检测」看本机装了哪些", style="Muted.TLabel")
        self.tools_summary.pack(side="left")
        ttk.Button(bar, text="检测", style="Accent.TButton", command=self.refresh_tools).pack(side="right")
        ttk.Button(bar, text="安装所选中", command=self.install_selected).pack(side="right", padx=6)
        ttk.Button(bar, text="打开项目主页", command=self.open_homepage).pack(side="right")

        frame, self.tools_tree = W.make_tree(tab, [
            ("name", "工具", 110, "w"), ("stars", "★", 60, "center"), ("desc", "说明", 300, "w"),
            ("state", "状态", 60, "w"), ("ver", "本地版本", 250, "w"), ("repo", "GitHub", 200, "w")], height=16)
        frame.pack(fill="both", expand=True, pady=(8, 0))

    def refresh_tools(self):
        self.tools_summary.configure(text="检测中…")
        W.run_bg(self, IG.detect, self._show_tools,
                 lambda e: self.tools_summary.configure(text="检测失败: %s" % str(e)[:120]))

    def _show_tools(self, det):
        self.detected = det
        t = self.tools_tree
        t.delete(*t.get_children())
        self.tool_rows = {}
        n_found = 0
        for tool in IG.TOOLS:
            d = det.get(tool["key"], {})
            found = bool(d.get("found"))
            n_found += 1 if found else 0
            iid = t.insert("", "end", values=(
                tool["name"], tool["stars"], tool["desc"], "已装" if found else "未装",
                (d.get("version") or "")[:60] if found else "—", tool["repo"]))
            self.tool_rows[iid] = tool["key"]
        self.tools_summary.configure(
            text="已装 %d / %d —— 选中未装的点「安装所选中」用 winget 装" % (n_found, len(IG.TOOLS)))

    def _sel_tool(self):
        sel = self.tools_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先在表格里选一行")
            return None
        return self.tool_rows.get(sel[0])

    def install_selected(self):
        key = self._sel_tool()
        if not key:
            return
        tool = next(t for t in IG.TOOLS if t["key"] == key)
        if not messagebox.askyesno("winget 安装", "用 winget 安装 %s（%s）？\n\n会弹 UAC/可能下载几十 MB。" % (
                tool["name"], tool["winget"])):
            return
        self.tools_summary.configure(text="正在 winget install %s …" % tool["id" if "id" in tool else "name"])

        def done(res):
            rc, out = res
            self.tools_summary.configure(text="%s 安装结束 rc=%s：%s" % (
                tool["name"], rc, " ".join((out or "").split())[-120:]))
            self.refresh_tools()

        W.run_bg(self, lambda: IG.install_tool(key), done,
                 lambda e: self.tools_summary.configure(text="安装出错: %s" % str(e)[:120]))

    def open_homepage(self):
        key = self._sel_tool()
        if not key:
            return
        tool = next(t for t in IG.TOOLS if t["key"] == key)
        webbrowser.open("https://github.com/" + tool["repo"])

    # ============================================================ winget 升级
    def _tab_winget(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  软件升级 (winget)  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.wg_summary = ttk.Label(bar, text="点「刷新」拉 winget upgrade 列表", style="Muted.TLabel")
        self.wg_summary.pack(side="left")
        ttk.Button(bar, text="刷新", style="Accent.TButton", command=self.refresh_winget).pack(side="right")
        ttk.Button(bar, text="升级选中", command=self.upgrade_selected).pack(side="right", padx=6)
        ttk.Button(bar, text="全部升级", command=self.upgrade_all).pack(side="right")

        frame, self.wg_tree = W.make_tree(tab, [
            ("name", "名称", 300, "w"), ("id", "ID", 240, "w"), ("ver", "当前", 120, "w"),
            ("avail", "可用", 120, "w"), ("src", "源", 80, "w")], height=18)
        frame.pack(fill="both", expand=True, pady=(8, 0))

    def refresh_winget(self):
        self.wg_summary.configure(text="查询 winget upgrade …（10 秒左右）")
        W.run_bg(self, IG.winget_upgradable, self._show_winget,
                 lambda e: self.wg_summary.configure(text="winget 查询失败: %s" % str(e)[:120]))

    def _show_winget(self, res):
        rows, rc, _out = res
        self.wg_rows = {}
        t = self.wg_tree
        t.delete(*t.get_children())
        for r in rows:
            iid = t.insert("", "end", values=(r["name"][:60], r["id"], r["ver"], r["avail"], r["source"]))
            self.wg_rows[iid] = r["id"]
        self.wg_summary.configure(text="可升级 %d 个（winget upgrade --include-unknown）" % len(rows))

    def upgrade_selected(self):
        sel = self.wg_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先选一行")
            return
        pid = self.wg_rows.get(sel[0])
        if not pid:
            return
        if not messagebox.askyesno("winget 升级", "升级 %s ？" % pid):
            return
        self.wg_summary.configure(text="正在升级 %s …" % pid)

        def done(res):
            rc, out = res
            self.wg_summary.configure(text="%s → rc=%s %s" % (pid, rc, " ".join((out or "").split())[-100:]))
            self.refresh_winget()

        W.run_bg(self, lambda: IG.winget_upgrade(pid), done,
                 lambda e: self.wg_summary.configure(text="升级失败: %s" % str(e)[:120]))

    def upgrade_all(self):
        ids = list(self.wg_rows.values())
        if not ids:
            messagebox.showinfo("提示", "先点「刷新」")
            return
        if not messagebox.askyesno("winget 全部升级", "依次升级 %d 个软件包？会很久。" % len(ids)):
            return

        def job():
            ok = 0
            for pid in ids:
                rc, out = IG.winget_upgrade(pid)
                ok += 1 if rc == 0 else 0
            return ok, len(ids)

        W.run_bg(self, job, lambda r: (self.wg_summary.configure(text="全部升级结束：成功 %d / %d" % r),
                                       self.refresh_winget()),
                 lambda e: self.wg_summary.configure(text="批量升级出错: %s" % str(e)[:120]))

    # ============================================================ osquery
    def _tab_osq(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  osquery 查询  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="预设").pack(side="left")
        self.osq_box = ttk.Combobox(bar, width=28, state="readonly",
                                    values=[n for n, _ in IG.OSQ_PRESETS])
        self.osq_box.current(0)
        self.osq_box.pack(side="left", padx=(4, 8))
        self.osq_box.bind("<<ComboboxSelected>>", self._on_osq_preset)
        ttk.Button(bar, text="执行", style="Accent.TButton", command=self.run_osq).pack(side="left")

        f1, self.osq_sql = W.scrolled_text(tab, height=3, readonly=False)
        f1.pack(fill="x", pady=(8, 0))
        f2, self.osq_out = W.scrolled_text(tab, height=18)
        f2.pack(fill="both", expand=True, pady=(6, 0))
        self._on_osq_preset()

    def _on_osq_preset(self, _e=None):
        name = self.osq_box.get()
        for n, sql in IG.OSQ_PRESETS:
            if n == name:
                W.set_text(self.osq_sql, sql)
                break

    def run_osq(self):
        sql = self.osq_sql.get("1.0", "end").strip()
        if not sql:
            return
        W.set_text(self.osq_out, "查询中…")

        def done(res):
            rows, err = res
            if err:
                W.set_text(self.osq_out, "osquery 不可用：\n%s" % err)
            else:
                W.set_text(self.osq_out, _text_table(rows) + "\n\n共 %d 行" % len(rows or []))

        W.run_bg(self, lambda: IG.osquery(sql), done,
                 lambda e: W.set_text(self.osq_out, "出错: %s" % e))

    # ============================================================ nmap
    def _tab_nmap(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  nmap 服务识别  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="目标").pack(side="left")
        self.nm_target = ttk.Entry(bar, width=24)
        self.nm_target.insert(0, "127.0.0.1")
        self.nm_target.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="端口").pack(side="left")
        self.nm_ports = ttk.Entry(bar, width=16)
        self.nm_ports.insert(0, "1-1024")
        self.nm_ports.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="扫描（-sV）", style="Accent.TButton", command=self.run_nmap).pack(side="left")
        ttk.Label(bar, text="需装 nmap（工具清单里可以一键装）", style="Muted.TLabel").pack(side="left", padx=8)

        f, self.nm_out = W.scrolled_text(tab, height=20)
        f.pack(fill="both", expand=True, pady=(8, 0))

    def run_nmap(self):
        target = self.nm_target.get().strip()
        ports = self.nm_ports.get().strip() or "1-1024"
        if not target:
            return
        W.set_text(self.nm_out, "nmap -sV %s -p %s …（可能要几十秒）" % (target, ports))

        def done(res):
            rows, err = res
            if err:
                W.set_text(self.nm_out, str(err))
            else:
                lines = ["%-16s %-6s %-8s %-14s %s" % ("host", "port", "state", "service", "version")]
                for r in rows or []:
                    lines.append("%-16s %-6s %-8s %-14s %s" % (
                        r["host"], r["port"], r["state"], r["service"], r["version"]))
                W.set_text(self.nm_out, "\n".join(lines) + "\n\n共 %d 条" % len(rows or []))

        W.run_bg(self, lambda: IG.nmap_scan(target, ports), done,
                 lambda e: W.set_text(self.nm_out, "出错: %s" % e))

    # ============================================================ iperf3
    def _tab_iperf(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  iperf3 测速  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="服务器").pack(side="left")
        self.ip_host = ttk.Combobox(bar, width=26, values=IG.IPERF_SERVERS)
        self.ip_host.insert(0, IG.IPERF_SERVERS[0])
        self.ip_host.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="端口").pack(side="left")
        self.ip_port = ttk.Entry(bar, width=7)
        self.ip_port.insert(0, "5201")
        self.ip_port.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="秒").pack(side="left")
        self.ip_secs = ttk.Entry(bar, width=5)
        self.ip_secs.insert(0, "5")
        self.ip_secs.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="开始测速", style="Accent.TButton", command=self.run_iperf).pack(side="left")
        ttk.Label(bar, text="需装 iperf3（工具清单里一键装）", style="Muted.TLabel").pack(side="left", padx=8)

        self.ip_result = ttk.Label(tab, text="", style="H1.TLabel")
        self.ip_result.pack(anchor="w", pady=(10, 4))
        f, self.ip_out = W.scrolled_text(tab, height=15)
        f.pack(fill="both", expand=True)

    def run_iperf(self):
        host = self.ip_host.get().strip()
        if not host:
            return
        try:
            port = int(self.ip_port.get() or 5201)
            secs = int(self.ip_secs.get() or 5)
        except ValueError:
            messagebox.showinfo("提示", "端口/秒数要填数字")
            return
        self.ip_result.configure(text="测速中 %s:%d（%ds）…" % (host, port, secs))
        W.set_text(self.ip_out, "")

        def done(res):
            if not res.get("ok"):
                self.ip_result.configure(text="失败")
                W.set_text(self.ip_out, res.get("err", "未知错误"))
                return
            self.ip_result.configure(text="%.1f Mbps" % res["mbps"])
            W.set_text(self.ip_out, "%s  %s:%d\n%.2f Mbps  (%.1f MB/s)" % (
                res["direction"], res["host"], res["port"], res["mbps"], res["mbps"] / 8))

        W.run_bg(self, lambda: IG.iperf3_test(host, port, secs), done,
                 lambda e: self.ip_result.configure(text="出错: %s" % str(e)[:120]))


    # 首次进入页面就自动检测，不用先点「检测」
    def on_show(self):
        if not self.detected:
            self.refresh_tools()
