# -*- coding: utf-8 -*-
"""opsbox GUI：运维工具页（C 盘清理 / DNS 排查 / 启动项管理）"""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .. import cleanup, dnscheck, startup
from ..util import human_size
from . import widgets as W
from .pages_core import BasePage


# ================================================================== C 盘清理
class CleanPage(BasePage):
    title = "C 盘清理"

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="C 盘清理扫描", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="扫描临时文件 / 缓存 / 更新残留，勾选后一键清理（默认只勾选安全项）",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 8))

        head = ttk.Frame(self)
        head.pack(fill="x")
        self.disk_label = ttk.Label(head, text="C 盘：读取中…", style="TLabel")
        self.disk_label.pack(side="left")
        self.progress = ttk.Progressbar(head, maximum=100, style="Horizontal.TProgressbar")
        self.progress.pack(side="left", fill="x", expand=True, padx=12)

        btns = ttk.Frame(self)
        btns.pack(fill="x", pady=8)
        ttk.Button(btns, text="扫描垃圾", style="Accent.TButton", command=self.scan).pack(side="left")
        ttk.Button(btns, text="全选安全项", command=lambda: self.check_only(True)).pack(side="left", padx=6)
        ttk.Button(btns, text="全部取消", command=lambda: self.check_only(False)).pack(side="left")
        ttk.Button(btns, text="清理选中", style="Danger.TButton", command=self.clean_selected).pack(side="right")
        self.status = ttk.Label(self, text="点击「扫描垃圾」开始", style="Muted.TLabel")
        self.status.pack(anchor="w")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, pady=8)

        tab1 = ttk.Frame(nb, padding=8)
        nb.add(tab1, text="  垃圾清理  ")
        frame, self.tree = W.make_tree(tab1, [
            ("sel", "选", 36, "center"), ("name", "分类", 200, "w"), ("size", "大小", 90, "e"),
            ("files", "文件数", 70, "e"), ("safe", "安全", 60, "center"), ("desc", "说明", 380, "w")], height=16)
        frame.pack(fill="both", expand=True)
        ttk.Label(tab1, text="提示：点击某一行即可勾选/取消（窗口不缩放时可直接点「选」列）",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 0))
        self.tree.bind("<Button-1>", self.on_click)

        tab2 = ttk.Frame(nb, padding=8)
        nb.add(tab2, text="  大文件  ")
        bar = ttk.Frame(tab2)
        bar.pack(fill="x")
        ttk.Label(bar, text="目录").pack(side="left")
        self.big_root = ttk.Entry(bar, width=18)
        self.big_root.insert(0, "C:\\")
        self.big_root.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="大于(MB)").pack(side="left")
        self.big_min = ttk.Entry(bar, width=6)
        self.big_min.insert(0, "100")
        self.big_min.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="开始扫描大文件", command=self.scan_big).pack(side="left")
        self.big_status = ttk.Label(bar, text="", style="Muted.TLabel")
        self.big_status.pack(side="left", padx=10)
        frame2, self.big_tree = W.make_tree(tab2, [
            ("size", "大小", 90, "e"), ("path", "路径", 660, "w")], height=16)
        frame2.pack(fill="both", expand=True, pady=(8, 0))

        self.results = []
        self.row_map = {}
        self.loaded = False

    # ---------------- 展示
    def on_show(self):
        self.refresh_disk()
        if not self.loaded:
            self.scan()

    def refresh_disk(self):
        d = cleanup.disk_overview("C:\\")
        self.disk_label.configure(text="C 盘：已用 %s / %s（%.0f%%），可用 %s" % (
            human_size(d["used"]), human_size(d["total"]), d["percent"], human_size(d["free"])))
        self.progress["value"] = d["percent"]

    # ---------------- 扫描
    def scan(self):
        self.status.configure(text="扫描中…（枚举临时目录，几秒钟）")
        W.run_bg(self, cleanup.scan, self.show_results,
                 lambda e: self.status.configure(text="扫描失败: %s" % e))

    def show_results(self, results):
        self.results = results
        self.loaded = True
        self.tree.delete(*self.tree.get_children())
        self.row_map = {}
        total = 0
        for r in results:
            r["checked"] = bool(r["default"] and r["safe"] and r["bytes"] > 0)
            if r["checked"]:
                total += r["bytes"]
            iid = self.tree.insert("", "end", values=self._row(r))
            self.row_map[iid] = r
        self.status.configure(text="扫描完成：可清理合计 %s（已勾选）。点某一行可切换勾选。" % human_size(total))
        self._update_title(total)
        self.refresh_disk()

    def _row(self, r):
        return ("☑" if r.get("checked") else "☐", r["name"], human_size(r["bytes"]) if r["bytes"] else "-",
                r["files"] if r["files"] else "-", "是" if r["safe"] else "谨慎", r["desc"])

    def _update_title(self, total=None):
        if total is None:
            total = sum(r["bytes"] for r in self.results if r.get("checked"))
        self.app.set_status("C 盘清理：已选 %s" % human_size(total))

    def on_click(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or iid not in self.row_map:
            return
        r = self.row_map[iid]
        if r["bytes"] <= 0:
            return
        r["checked"] = not r.get("checked")
        self.tree.item(iid, values=self._row(r))
        self._update_title()

    def check_only(self, flag):
        for iid, r in self.row_map.items():
            if r["bytes"] <= 0:
                continue
            r["checked"] = bool(flag and r["safe"])
            self.tree.item(iid, values=self._row(r))
        self._update_title()

    # ---------------- 清理
    def clean_selected(self):
        chosen = [r for r in self.results if r.get("checked") and r["bytes"] > 0]
        if not chosen:
            messagebox.showinfo("提示", "还没有选择要清理的项目")
            return
        total = sum(r["bytes"] for r in chosen)
        risky = [r["name"] for r in chosen if not r["safe"]]
        msg = "将清理 %d 个分类，预计释放 %s。\n\n%s\n\n确认继续？" % (
            len(chosen), human_size(total), "\n".join("· " + r["name"] for r in chosen))
        if risky:
            msg += "\n\n注意：包含需要谨慎处理的项：\n" + "\n".join("· " + n for n in risky)
        if not messagebox.askyesno("确认清理", msg):
            return

        ids = [r["id"] for r in chosen]
        self.status.configure(text="清理中…")

        def job():
            return cleanup.clean(ids)

        W.run_bg(self, job, self.after_clean, lambda e: self.status.configure(text="清理失败: %s" % e))

    def after_clean(self, res):
        text = "清理完成：释放 %s，删除 %d 个文件，跳过 %d 个（占用/权限不足）" % (
            human_size(res["freed"]), res["deleted"], res["skipped"])
        self.status.configure(text=text)
        messagebox.showinfo("清理结果", text)
        self.scan()
        self.refresh_disk()

    # ---------------- 大文件
    def scan_big(self):
        root = self.big_root.get().strip() or "C:\\"
        try:
            min_mb = float(self.big_min.get() or 100)
        except ValueError:
            min_mb = 100
        self.big_status.configure(text="扫描中… 全盘遍历可能需要 1~3 分钟")
        self.big_tree.delete(*self.big_tree.get_children())

        def job():
            return cleanup.find_large_files(root, int(min_mb * 1024 * 1024), limit=45)

        def done(found):
            for f in found:
                self.big_tree.insert("", "end", values=(human_size(f["size"]), f["path"]))
            self.big_status.configure(text="找到 %d 个超过 %g MB 的文件" % (len(found), min_mb))

        W.run_bg(self, job, done, lambda e: self.big_status.configure(text="失败: %s" % e))


# ================================================================== DNS 排查
class DnsPage(BasePage):
    title = "DNS 排查"

    COMMON = ["www.baidu.com", "www.qq.com", "github.com", "www.taobao.com", "www.microsoft.com"]

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="DNS 排查", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="系统 DNS 配置 / hosts 劫持 / 解析耗时 / 公共 DNS 对比 / 连通性",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 8))

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Label(bar, text="域名").pack(side="left")
        self.domain = ttk.Combobox(bar, values=self.COMMON, width=30)
        self.domain.insert(0, "www.baidu.com")
        self.domain.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="开始排查", style="Accent.TButton", command=self.run_diag).pack(side="left")
        ttk.Button(bar, text="刷新 DNS 缓存", command=self.flush).pack(side="right")
        ttk.Button(bar, text="编辑 hosts", command=self.open_hosts).pack(side="right", padx=6)

        self.summary = ttk.Label(self, text="就绪", style="Muted.TLabel")
        self.summary.pack(anchor="w", pady=(8, 4))

        frame, self.tree = W.make_tree(self, [
            ("level", "级别", 80, "center"), ("title", "检查项", 240, "w"), ("detail", "详情", 620, "w")], height=18)
        frame.pack(fill="both", expand=True)

    def run_diag(self):
        domain = self.domain.get().strip()
        if not domain:
            return
        self.summary.configure(text="排查中：%s …" % domain)

        def job():
            return dnscheck.diagnose(domain)

        W.run_bg(self, job, self.render, lambda e: self.summary.configure(text="排查失败: %s" % e))

    def render(self, rep):
        self.tree.delete(*self.tree.get_children())
        order = {"fail": 0, "warn": 1, "ok": 2}
        for c in sorted(rep.get("checks", []), key=lambda x: order.get(x["level"], 3)):
            self.tree.insert("", "end", values=(W.level_tag(c["level"]), c["title"], c.get("detail", "")))
        s = rep.get("summary", {})
        dns = ", ".join(rep.get("system_dns") or []) or "未配置"
        self.summary.configure(text="%s · 系统 DNS: %s · 失败 %d 项，警告 %d 项" % (
            s.get("conclusion", ""), dns, s.get("fail", 0), s.get("warn", 0)))
        self.app.ai_context = dnscheck.report_lines(rep)
        self.app.set_status("DNS 排查完成")

    def flush(self):
        def job():
            return dnscheck.flush_dns()

        def done(res):
            ok, out = res
            self.summary.configure(text="DNS 缓存已刷新" if ok else ("刷新失败: " + out[:120]))

        W.run_bg(self, job, done)

    def open_hosts(self):
        try:
            os.startfile(dnscheck.HOSTS_PATH)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("打开失败", str(exc))


# ================================================================== 启动项
class StartupPage(BasePage):
    title = "启动项"

    def __init__(self, app):
        super().__init__(app)
        ttk.Label(self, text="启动项管理", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="注册表 Run/RunOnce + 启动文件夹；禁用后可随时恢复（备份在 %LOCALAPPDATA%\\opsbox）",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 8))

        btns = ttk.Frame(self)
        btns.pack(fill="x")
        ttk.Button(btns, text="刷新", style="Accent.TButton", command=self.load).pack(side="left")
        ttk.Button(btns, text="禁用 / 恢复", command=self.toggle).pack(side="left", padx=6)
        ttk.Button(btns, text="彻底删除", style="Danger.TButton", command=self.delete).pack(side="left")
        ttk.Button(btns, text="打开位置", command=self.reveal).pack(side="left", padx=6)
        self.status = ttk.Label(btns, text="", style="Muted.TLabel")
        self.status.pack(side="left", padx=12)

        frame, self.tree = W.make_tree(self, [
            ("state", "状态", 70, "center"), ("name", "名称", 180, "w"),
            ("command", "命令", 520, "w"), ("source", "来源", 260, "w")], height=20,
            show="tree headings")
        frame.pack(fill="both", expand=True, pady=10)
        self.tree.heading("#0", text="")
        self.tree.column("#0", width=30, stretch=False)
        self.tree.bind("<Double-1>", lambda e: self.toggle())

        self.items = []
        self.row_map = {}
        self.loaded = False
        self._icons = []

    def on_show(self):
        if not self.loaded:
            self.load()

    def load(self):
        self.status.configure(text="读取中…")
        W.run_bg(self, startup.list_items, self.show, lambda e: self.status.configure(text="读取失败: %s" % e))

    def show(self, items):
        from .. import icons

        self.items = items
        self.loaded = True
        self.tree.delete(*self.tree.get_children())
        self.row_map = {}
        self._icons = []
        for it in items:
            state = "启用" if it["enabled"] else "已禁用"
            if it.get("tm_disabled"):
                state = "任务管理器已禁"
            photo = None
            path = self._icon_path(it)
            if path:
                try:
                    photo = icons.icon_photo(path)
                except Exception:
                    photo = None
            if photo is not None:
                self._icons.append(photo)
            iid = self.tree.insert("", "end", text="", image=(photo or ""),
                                   values=(state, it["name"], it["command"], it["source"]))
            self.row_map[iid] = it
        enabled = sum(1 for i in items if i["enabled"])
        self.status.configure(text="共 %d 项，启用 %d 项" % (len(items), enabled))

    @staticmethod
    def _icon_path(it):
        """从启动项里取出可用于取图标的文件路径"""
        cmd = (it.get("command") or "").strip()
        if not cmd:
            return None
        if it.get("kind") == "folder":
            return cmd if os.path.isfile(cmd) else None
        exe = cmd[1:].split('"')[0] if cmd.startswith('"') else cmd.split(" ")[0]
        return exe if exe and os.path.isfile(exe) else None

    def _selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先选中一行")
            return None
        return self.row_map.get(sel[0])

    def toggle(self):
        it = self._selected()
        if not it:
            return
        if it["enabled"]:
            if not messagebox.askyesno("禁用启动项", "禁用后在下次开机不会自启，可随时恢复。\n\n%s\n%s" % (
                    it["name"], it["command"])):
                return
            ok, msg = startup.disable(it["id"])
        else:
            ok, msg = startup.enable(it["id"])
        (messagebox.showinfo if ok else messagebox.showerror)("结果", msg)
        self.load()

    def delete(self):
        it = self._selected()
        if not it:
            return
        if not messagebox.askyesno("彻底删除", "删除后不可恢复（禁用才是可恢复的）。\n\n%s\n%s" % (
                it["name"], it["command"])):
            return
        ok, msg = startup.delete(it["id"])
        (messagebox.showinfo if ok else messagebox.showerror)("结果", msg)
        self.load()

    def reveal(self):
        it = self._selected()
        if not it:
            return
        target = it["command"]
        if it["kind"] == "registry":
            target = target.split('"')[1] if target.startswith('"') else target.split(" ")[0]
        startup.reveal(target)
