# -*- coding: utf-8 -*-
"""opsbox GUI：文件管理（C/D 盘大文件扫描 + 清理建议 + 系统垃圾 + 目录占用）"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk

from .. import cleanup, hardware
from ..util import fmt_time, human_size
from . import widgets as W
from .pages_core import BasePage


class FilesPage(BasePage):
    title = "文件管理"

    def __init__(self, app):
        super().__init__(app)
        self.big_files = []
        self.big_rows = {}
        self.junk = []
        self.junk_rows = {}
        self.loaded = False

        ttk.Label(self, text="文件管理", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="扫描 C 盘 / D 盘的大文件，给出清理建议并执行清理（进回收站，可恢复）",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 8))

        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Label(bar, text="磁盘").pack(side="left")
        self.drive = ttk.Combobox(bar, width=8, values=self._drives(), state="readonly")
        self.drive.set("C:\\")
        self.drive.pack(side="left", padx=(4, 10))
        ttk.Label(bar, text="大于 (MB)").pack(side="left")
        self.min_mb = ttk.Entry(bar, width=7)
        self.min_mb.insert(0, "100")
        self.min_mb.pack(side="left", padx=(4, 10))
        self.min_mb.bind("<Return>", lambda e: self.scan_big())
        self.btn_scan = ttk.Button(bar, text="扫描大文件", style="Accent.TButton", command=self.scan_big)
        self.btn_scan.pack(side="left")
        self.status = ttk.Label(bar, text="就绪", style="Muted.TLabel")
        self.status.pack(side="left", padx=10)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, pady=8)
        self.nb = nb
        self._tab_big(nb)
        self._tab_junk(nb)
        self._tab_dir(nb)

    @staticmethod
    def _drives():
        try:
            vols = hardware.volumes()
        except Exception:
            vols = []
        return [v["mount"] for v in vols] or ["C:\\"]

    # ============================================================ 大文件
    def _tab_big(self, nb):
        tab = ttk.Frame(nb, padding=8)
        nb.add(tab, text="  大文件扫描  ")

        frame, self.big_tree = W.make_tree(tab, [
            ("sel", "选", 34, "center"), ("size", "大小", 90, "e"), ("kind", "清理建议", 210, "w"),
            ("mtime", "修改时间", 140, "w"), ("path", "路径", 560, "w")], height=16)
        frame.pack(fill="both", expand=True)
        self.big_tree.bind("<Button-1>", self._on_big_click)
        self.big_tree.tag_configure("clean", foreground="#3fb950")
        self.big_tree.tag_configure("suspect", foreground="#d29922")
        self.big_tree.tag_configure("keep", foreground="#f85149")

        btns = ttk.Frame(tab)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="全选「可清理」", command=lambda: self._check_big(True)).pack(side="left")
        ttk.Button(btns, text="全部取消", command=lambda: self._check_big(False)).pack(side="left", padx=6)
        ttk.Button(btns, text="打开位置", command=self._reveal_big).pack(side="left")
        ttk.Button(btns, text="AI 标注可清理性", command=self.ai_classify).pack(side="left", padx=6)
        ttk.Button(btns, text="全选 AI·可清理", command=self._select_ai_clean).pack(side="left")
        ttk.Button(btns, text="删除选中（移到回收站）", style="Danger.TButton",
                   command=self._delete_big).pack(side="right")
        self.big_summary = ttk.Label(tab, text="先点上面的「扫描大文件」", style="Muted.TLabel")
        self.big_summary.pack(anchor="w", pady=(6, 0))

    def scan_big(self):
        root = (self.drive.get() or "C:\\").strip()
        if not root.endswith("\\"):
            root += "\\"
        try:
            mb = float(self.min_mb.get() or 100)
        except ValueError:
            mb = 100.0
        self.status.configure(text="扫描 %s 中… 全盘遍历可能需要 1~3 分钟，请稍候" % root)
        self.btn_scan.configure(state="disabled")
        self.big_tree.delete(*self.big_tree.get_children())
        self.big_files = []
        self.big_rows = {}
        self._scanning = True
        self._scan_count = 0

        def job():
            def progress(n):
                self._scan_count = n
            return cleanup.find_large_files(root, int(mb * 1024 * 1024), limit=200, progress=progress)

        W.run_bg(self, job, self.show_big, self._scan_error)
        self.after(500, self._tick_scan)

    def _tick_scan(self):
        if not getattr(self, "_scanning", False):
            return
        self.status.configure(text="扫描 %s 中… 已遍历 %d 个目录" % (self.drive.get(), self._scan_count))
        self.after(500, self._tick_scan)

    def show_big(self, found):
        self._scanning = False
        self.btn_scan.configure(state="normal")
        for f in found:
            f["label"] = cleanup.classify_bigfile(f["path"])
            f["checked"] = False
            f["ai_label"] = ""
            f["ai_why"] = ""
            try:
                f["mtime"] = os.path.getmtime(f["path"])
            except OSError:
                f["mtime"] = 0
        self.big_files = found
        self.big_rows = {}
        self.big_iids = []
        for f in found:
            iid = self.big_tree.insert("", "end", values=(
                "☐", human_size(f["size"]), f["label"], fmt_time(f["mtime"]), f["path"]))
            self.big_rows[iid] = f
            self.big_iids.append(iid)
        total = sum(f["size"] for f in found)
        cleanable = sum(f["size"] for f in found if "可清理" in f["label"])
        self.big_summary.configure(
            text="找到 %d 个大文件，合计 %s；其中建议可清理 %s。点击行可勾选，再点右下「删除选中」" % (
                len(found), human_size(total), human_size(cleanable)))
        self.status.configure(text="扫描完成：%s · %d 个文件" % (self.drive.get(), len(found)))

    def _scan_error(self, exc):
        self._scanning = False
        self.btn_scan.configure(state="normal")
        self.status.configure(text="扫描失败: %s" % exc)

    def _on_big_click(self, event):
        iid = self.big_tree.identify_row(event.y)
        if not iid or iid not in self.big_rows:
            return
        f = self.big_rows[iid]
        f["checked"] = not f.get("checked")
        self.big_tree.item(iid, values=("☑" if f["checked"] else "☐", human_size(f["size"]),
                                        f["label"], fmt_time(f["mtime"]), f["path"]))
        self._update_big_summary()

    def _check_big(self, flag):
        for iid, f in self.big_rows.items():
            f["checked"] = bool(flag and "可清理" in f["label"])
            self.big_tree.item(iid, values=("☑" if f["checked"] else "☐", human_size(f["size"]),
                                            f["label"], fmt_time(f["mtime"]), f["path"]))
        self._update_big_summary()

    def _update_big_summary(self):
        chosen = [f for f in self.big_files if f.get("checked")]
        self.status.configure(text="已选 %d 个文件，%s" % (len(chosen), human_size(sum(f["size"] for f in chosen))))

    # ---------------- AI 标注：把路径+文件名发给模型，按结果上色 ----------------
    AI_PROMPT = (
        "你是 Windows 磁盘清理助手。下面每行是一个大文件：序号|大小|路径。\n"
        "请判断每个文件能否清理，只输出 JSON（不要解释、不要 markdown 代码块）：\n"
        '{"items":[{"i":0,"label":"clean","why":"不超过18字"}]}\n'
        "label 取值：clean=明确可清理（临时文件/缓存/日志/崩溃转储/下载残留）；"
        "suspect=疑似可清理，要看用户还需不需要（视频/压缩包/安装镜像/来源不明的大文件）；"
        "keep=不能清理（系统文件、程序文件、用户数据如文档/照片/数据库/工程文件）。\n"
    )

    def ai_classify(self):
        if not self.big_files:
            messagebox.showinfo("提示", "先扫描大文件")
            return
        from .. import ai
        cfg = ai.load_config()
        if not cfg:
            messagebox.showwarning("提示", "还没有配置 AI（AI 助手页 → 设置）")
            return
        sample = self.big_files[:80]
        lines = ["%d|%s|%s" % (i, human_size(f["size"]), f["path"]) for i, f in enumerate(sample)]
        prompt = self.AI_PROMPT + "\n" + "\n".join(lines)
        self.status.configure(text="AI 正在标注 %d 个文件…" % len(sample))
        messages = [{"role": "system", "content": ai.SYSTEM_PROMPT},
                    {"role": "user", "content": prompt}]
        W.run_bg(self, lambda: ai.chat(cfg, messages, model=cfg.get("model"), stream=False, timeout=180),
                 self._apply_ai, self._ai_failed)

    def _ai_failed(self, exc):
        self.status.configure(text="AI 标注失败: %s" % exc)
        messagebox.showerror("AI 标注失败", str(exc)[:400])

    def _apply_ai(self, text):
        import json
        import re as _re

        m = _re.search(r"\{.*\}", text or "", _re.S)
        if not m:
            messagebox.showerror("AI 返回无法解析", (text or "")[:300])
            return
        try:
            data = json.loads(m.group(0))
            items = data.get("items", []) if isinstance(data, dict) else data
        except ValueError:
            messagebox.showerror("AI 返回无法解析", (text or "")[:300])
            return

        zh = {"clean": "可清理", "suspect": "疑似可清理", "keep": "不能清理"}
        n = {"clean": 0, "suspect": 0, "keep": 0}
        for it in items:
            try:
                i = int(it.get("i", it.get("index", -1)))
            except (TypeError, ValueError):
                continue
            if i < 0 or i >= len(self.big_files):
                continue
            label = str(it.get("label", "")).lower()
            if label not in zh:
                continue
            f = self.big_files[i]
            f["ai_label"] = label
            f["ai_why"] = str(it.get("why", ""))[:24]
            n[label] += 1
            iid = self.big_iids[i]
            vals = list(self.big_tree.item(iid, "values"))
            vals[2] = "AI·%s｜%s" % (zh[label], f["ai_why"])
            self.big_tree.item(iid, values=vals, tags=(label,))
        self.big_summary.configure(
            text="AI 标注完成：可清理 %d · 疑似 %d · 不能清理 %d（绿=可清理 / 黄=疑似 / 红=别动）" % (
                n["clean"], n["suspect"], n["keep"]))
        self.status.configure(text="AI 标注完成")

    def _select_ai_clean(self):
        cnt = 0
        for i, f in enumerate(self.big_files):
            if f.get("ai_label") != "clean":
                continue
            f["checked"] = True
            cnt += 1
            iid = self.big_iids[i]
            vals = list(self.big_tree.item(iid, "values"))
            vals[0] = "☑"
            self.big_tree.item(iid, values=vals, tags=("clean",))
        self.status.configure(text="已勾选 %d 个 AI 判定可清理的文件" % cnt)

    def _selected_big(self):
        sel = self.big_tree.selection()
        if not sel:
            return None
        return self.big_rows.get(sel[0])

    def _reveal_big(self):
        f = self._selected_big()
        if f:
            try:
                os.startfile(os.path.dirname(f["path"]))
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("打开失败", str(exc))

    def _delete_big(self):
        chosen = [f for f in self.big_files if f.get("checked")]
        if not chosen:
            messagebox.showinfo("提示", "还没有勾选任何文件（点一下行即可勾选）")
            return
        total = sum(f["size"] for f in chosen)
        names = "\n".join("· " + f["path"] for f in chosen[:12])
        if len(chosen) > 12:
            names += "\n… 以及另外 %d 个" % (len(chosen) - 12)
        if not messagebox.askyesno(
                "确认删除",
                "将把 %d 个文件移入回收站（可以恢复），共 %s\n\n%s\n\n继续？" % (len(chosen), human_size(total), names)):
            return
        self.status.configure(text="删除中…")

        def job():
            return cleanup.recycle_paths([f["path"] for f in chosen])

        W.run_bg(self, job, self._after_delete, lambda e: self.status.configure(text="删除失败: %s" % e))

    def _after_delete(self, result):
        ok, failed = result
        msg = "已移入回收站 %d 个文件" % ok
        if failed:
            msg += "，%d 个失败（可能被占用或权限不足）" % len(failed)
        messagebox.showinfo("删除结果", msg)
        self.status.configure(text=msg)
        self.scan_big()

    # ============================================================ 系统垃圾
    def _tab_junk(self, nb):
        tab = ttk.Frame(nb, padding=8)
        nb.add(tab, text="  系统垃圾清理  ")

        frame, self.junk_tree = W.make_tree(tab, [
            ("sel", "选", 34, "center"), ("name", "分类", 210, "w"), ("size", "大小", 90, "e"),
            ("files", "文件数", 70, "e"), ("safe", "安全", 56, "center"), ("desc", "说明", 360, "w")],
            height=16)
        frame.pack(fill="both", expand=True)
        self.junk_tree.bind("<Button-1>", self._on_junk_click)

        btns = ttk.Frame(tab)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="重新扫描", style="Accent.TButton", command=self.scan_junk).pack(side="left")
        ttk.Button(btns, text="全选安全项", command=lambda: self._check_junk(True)).pack(side="left", padx=6)
        ttk.Button(btns, text="全部取消", command=lambda: self._check_junk(False)).pack(side="left")
        ttk.Button(btns, text="清理选中", style="Danger.TButton", command=self._clean_junk).pack(side="right")
        self.junk_status = ttk.Label(tab, text="点「重新扫描」开始", style="Muted.TLabel")
        self.junk_status.pack(anchor="w", pady=(6, 0))

    def scan_junk(self):
        self.junk_status.configure(text="扫描中…")
        W.run_bg(self, cleanup.scan, self.show_junk, lambda e: self.junk_status.configure(text="失败: %s" % e))

    def show_junk(self, results):
        self.junk = results
        self.junk_rows = {}
        self.junk_tree.delete(*self.junk_tree.get_children())
        total = 0
        for r in results:
            r["checked"] = bool(r["default"] and r["safe"] and r["bytes"] > 0)
            if r["checked"]:
                total += r["bytes"]
            iid = self.junk_tree.insert("", "end", values=self._junk_row(r))
            self.junk_rows[iid] = r
        self.junk_status.configure(text="扫描完成：可清理合计 %s（已勾选）· 点某一行可切换勾选" % human_size(total))

    @staticmethod
    def _junk_row(r):
        return ("☑" if r.get("checked") else "☐", r["name"],
                human_size(r["bytes"]) if r["bytes"] else "-", r["files"] or "-",
                "是" if r["safe"] else "谨慎", r["desc"])

    def _on_junk_click(self, event):
        iid = self.junk_tree.identify_row(event.y)
        if not iid or iid not in self.junk_rows:
            return
        r = self.junk_rows[iid]
        if r["bytes"] <= 0:
            return
        r["checked"] = not r.get("checked")
        self.junk_tree.item(iid, values=self._junk_row(r))

    def _check_junk(self, flag):
        for iid, r in self.junk_rows.items():
            if r["bytes"] <= 0:
                continue
            r["checked"] = bool(flag and r["safe"])
            self.junk_tree.item(iid, values=self._junk_row(r))

    def _clean_junk(self):
        chosen = [r for r in self.junk if r.get("checked") and r["bytes"] > 0]
        if not chosen:
            messagebox.showinfo("提示", "还没有选择要清理的项目")
            return
        total = sum(r["bytes"] for r in chosen)
        risky = [r["name"] for r in chosen if not r["safe"]]
        msg = "将清理 %d 个分类，预计释放 %s。\n\n%s" % (
            len(chosen), human_size(total), "\n".join("· " + r["name"] for r in chosen))
        if risky:
            msg += "\n\n注意：含谨慎项：\n" + "\n".join("· " + n for n in risky)
        if not messagebox.askyesno("确认清理", msg):
            return
        self.junk_status.configure(text="清理中…")
        W.run_bg(self, lambda: cleanup.clean([r["id"] for r in chosen]), self._after_junk_clean,
                 lambda e: self.junk_status.configure(text="清理失败: %s" % e))

    def _after_junk_clean(self, res):
        text = "清理完成：释放 %s，删除 %d 个文件，跳过 %d 个（占用/权限不足）" % (
            human_size(res["freed"]), res["deleted"], res["skipped"])
        self.junk_status.configure(text=text)
        messagebox.showinfo("清理结果", text)
        self.scan_junk()

    # ============================================================ 目录占用
    def _tab_dir(self, nb):
        tab = ttk.Frame(nb, padding=8)
        nb.add(tab, text="  目录占用  ")
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Button(bar, text="扫描目录占用", style="Accent.TButton", command=self.scan_dir).pack(side="left")
        self.dir_status = ttk.Label(bar, text="统计所选磁盘根目录下各文件夹大小（C:\\Windows 可能较慢）",
                                    style="Muted.TLabel")
        self.dir_status.pack(side="left", padx=10)

        frame, self.dir_tree = W.make_tree(tab, [
            ("size", "大小", 100, "e"), ("pct", "占比", 70, "e"), ("name", "目录", 620, "w")], height=16)
        frame.pack(fill="both", expand=True, pady=(8, 0))

    def scan_dir(self):
        root = (self.drive.get() or "C:\\").strip()
        if not root.endswith("\\"):
            root += "\\"
        self.dir_status.configure(text="统计 %s 中…" % root)

        def job():
            items = []
            for entry in os.scandir(root):
                try:
                    if entry.is_dir(follow_symlinks=False):
                        items.append((entry.name, cleanup.dir_size(entry.path)))
                    else:
                        items.append((entry.name, entry.stat(follow_symlinks=False).st_size))
                except OSError:
                    continue
            items.sort(key=lambda x: x[1], reverse=True)
            return items

        W.run_bg(self, job, self.show_dir, lambda e: self.dir_status.configure(text="失败: %s" % e))

    def show_dir(self, items):
        self.dir_tree.delete(*self.dir_tree.get_children())
        total = sum(s for _n, s in items) or 1
        for name, size in items[:40]:
            self.dir_tree.insert("", "end", values=(
                human_size(size), "%.1f%%" % (size * 100.0 / total), name))
        self.dir_status.configure(text="共 %d 项，合计 %s" % (len(items), human_size(total)))

    # ============================================================ 生命周期
    def on_show(self):
        if not self.loaded:
            self.loaded = True
            self.scan_junk()
