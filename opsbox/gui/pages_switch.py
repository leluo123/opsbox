# -*- coding: utf-8 -*-
"""opsbox GUI · 交换机配置助手（Cisco / H3C / 华为）

界面结构：
  左：设备清单（新增 / 编辑 / 删除 / 测试 / 连接）
  右：3 个标签 ——
     ① 一键体检     半自动跑常用命令 → 摘要 + 发现的问题；「让 AI 解读」把原始输出丢给 AI
     ② 命令终端     常用命令下拉 + 任意命令输入 + 输出
     ③ 配置备份对比 备份当前配置 / 修改配置（改前自动备份）/ 备份之间 unified diff
"""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import messagebox, ttk

from .. import ai
from .. import switchnet as SW
from . import widgets as W
from .pages_core import BasePage


# ================================================================ 设备编辑对话框
class DeviceDialog(tk.Toplevel):
    def __init__(self, master, dev=None, on_save=None):
        super().__init__(master)
        self.title("交换机设备")
        self.configure(bg=W.BG)
        self.geometry("520x420")
        self.transient(master)
        self.grab_set()
        self.on_save = on_save
        self.dev = dict(dev or {})

        pad = ttk.Frame(self, padding=16)
        pad.pack(fill="both", expand=True)
        ttk.Label(pad, text="添加 / 编辑交换机", style="H1.TLabel").pack(anchor="w")
        ttk.Label(pad, text="Telnet(23) 或 SSH(22)；SSH 需要 paramiko（pip install paramiko）",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 10))

        form = ttk.Frame(pad)
        form.pack(fill="x")
        self.v_name = self._row(form, 0, "名称", self.dev.get("name", ""))
        self.v_host = self._row(form, 1, "IP / 地址", self.dev.get("host", ""))

        r = 2
        ttk.Label(form, text="协议", width=8).grid(row=r, column=0, sticky="w", pady=4)
        self.v_proto = ttk.Combobox(form, width=10, state="readonly", values=["telnet", "ssh"])
        self.v_proto.set(self.dev.get("proto", "telnet"))
        self.v_proto.grid(row=r, column=1, sticky="w", pady=4)
        self.v_proto.bind("<<ComboboxSelected>>", self._on_proto)

        ttk.Label(form, text="端口", width=6).grid(row=r, column=2, sticky="w")
        self.v_port = ttk.Entry(form, width=7)
        self.v_port.insert(0, str(self.dev.get("port") or (23 if self.dev.get("proto", "telnet") == "telnet" else 22)))
        self.v_port.grid(row=r, column=3, sticky="w")

        r = 3
        ttk.Label(form, text="厂商", width=8).grid(row=r, column=0, sticky="w", pady=4)
        self.v_vendor = ttk.Combobox(form, width=20, state="readonly",
                                     values=[SW.VENDOR_LABEL[k] for k in ("cisco", "h3c", "huawei")])
        cur = SW.VENDOR_LABEL.get(self.dev.get("vendor", "cisco"), SW.VENDOR_LABEL["cisco"])
        self.v_vendor.set(cur)
        self.v_vendor.grid(row=r, column=1, columnspan=2, sticky="w")

        r = 4
        self.v_user = self._row(form, r, "用户名", self.dev.get("user", ""))
        r = 5
        self.v_pass = self._row(form, r, "密码", "", show="*")
        r = 6
        self.v_savepw = tk.BooleanVar(value=bool(self.dev.get("save_password", True)))
        ttk.Checkbutton(form, text="把密码保存到本机 switches.json（不勾每次连接时再问）",
                        variable=self.v_savepw).grid(row=r, column=1, columnspan=3, sticky="w", pady=6)
        form.columnconfigure(1, weight=1)

        btns = ttk.Frame(pad)
        btns.pack(fill="x", pady=12)
        ttk.Button(btns, text="测试连通", command=self.test).pack(side="left")
        ttk.Button(btns, text="保存", style="Accent.TButton", command=self.save).pack(side="right")
        ttk.Button(btns, text="取消", command=self.destroy).pack(side="right", padx=6)

        self.msg = ttk.Label(pad, text="", style="Muted.TLabel")
        self.msg.pack(anchor="w")

    # ---------- 小部件
    def _row(self, parent, row, label, value, show=None):
        ttk.Label(parent, text=label, width=8).grid(row=row, column=0, sticky="w", pady=4)
        e = ttk.Entry(parent, show=show) if show else ttk.Entry(parent)   # noqa: E501
        e.insert(0, value or "")
        e.grid(row=row, column=1, columnspan=3, sticky="ew", pady=4)
        return e

    def _on_proto(self, _e=None):
        self.v_port.delete(0, "end")
        self.v_port.insert(0, "22" if self.v_proto.get() == "ssh" else "23")

    def collect(self):
        label2key = {v: k for k, v in SW.VENDOR_LABEL.items()}
        return {
            "name": self.v_name.get().strip() or self.v_host.get().strip(),
            "host": self.v_host.get().strip(),
            "port": int(self.v_port.get() or 23),
            "proto": self.v_proto.get(),
            "vendor": label2key.get(self.v_vendor.get(), "cisco"),
            "user": self.v_user.get().strip(),
            "password": self.v_pass.get() if self.v_savepw.get() else "",
            "save_password": bool(self.v_savepw.get()),
        }

    def test(self):
        dev = self.collect()
        if not dev["host"]:
            self.msg.configure(text="请填 IP")
            return
        self.msg.configure(text="连接 %s:%s …" % (dev["host"], dev["port"]))
        W.run_bg(self, lambda: SW.test_device(dev), lambda r: self.msg.configure(
            text=("[OK] " if r[0] else "[失败] ") + r[1][:120]),
            lambda e: self.msg.configure(text="测试出错: %s" % str(e)[:120]))

    def save(self):
        dev = self.collect()
        if not dev["host"]:
            messagebox.showwarning("提示", "IP 不能为空", parent=self)
            return
        SW.upsert_device(dev)
        if self.on_save:
            self.on_save()
        self.destroy()


# ================================================================ 页面
class SwitchPage(BasePage):
    title = "交换机"

    def __init__(self, app):
        super().__init__(app)
        self.devices = SW.load_devices()
        self.client = None
        self.cur_dev = None
        self.outputs = {}

        ttk.Label(self, text="交换机配置助手", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="Cisco / H3C / 华为：Telnet·SSH 登录 · 常用命令 · 一键体检 · 改配置前自动备份 · 差异对比",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 6))

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)

        # ---------------- 左：设备清单
        left = ttk.Frame(body, width=290)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)

        bar = ttk.Frame(left)
        bar.pack(fill="x")
        ttk.Button(bar, text="＋ 新增", command=self.add_device).pack(side="left")
        ttk.Button(bar, text="编辑", command=self.edit_device).pack(side="left", padx=4)
        ttk.Button(bar, text="删除", command=self.del_device).pack(side="left")

        frame, self.dev_tree = W.make_tree(left, [
            ("name", "名称", 110, "w"), ("vendor", "厂商", 70, "w"), ("addr", "地址", 118, "w")], height=16)
        frame.pack(fill="both", expand=True, pady=(6, 0))
        self.dev_tree.bind("<Double-1>", lambda e: self.connect_device())

        bar2 = ttk.Frame(left)
        bar2.pack(fill="x", pady=(6, 0))
        ttk.Button(bar2, text="测试连通", command=self.test_selected).pack(side="left")
        ttk.Button(bar2, text="连接", style="Accent.TButton", command=self.connect_device).pack(side="left", padx=4)
        ttk.Button(bar2, text="断开", command=self.disconnect).pack(side="left")

        self.left_status = ttk.Label(left, text="未连接", style="Muted.TLabel", wraplength=270)
        self.left_status.pack(anchor="w", pady=(6, 0))

        # ---------------- 右：3 个标签
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        self.conn_label = ttk.Label(right, text="未连接 —— 先在左边选中设备点「连接」", style="H1.TLabel")
        self.conn_label.pack(anchor="w")

        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True, pady=(6, 0))
        self.nb = nb
        self._tab_check(nb)
        self._tab_cmd(nb)
        self._tab_cfg(nb)

        self.refresh_devices()

    # ============================================================ 设备清单
    def refresh_devices(self):
        self.devices = SW.load_devices()
        t = self.dev_tree
        t.delete(*t.get_children())
        for d in self.devices:
            t.insert("", "end", iid=d.get("name"), values=(
                d.get("name", ""), SW.VENDOR_LABEL.get(d.get("vendor") or "cisco", "?").split("（")[0],
                "%s:%s" % (d.get("host"), d.get("port") or (22 if d.get("proto") == "ssh" else 23))))
        if not self.devices:
            self.left_status.configure(text="还没有设备：点「＋ 新增」填 IP / 厂商 / 账号")

    def _sel_dev(self):
        sel = self.dev_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先在左边选一台设备")
            return None
        name = sel[0]
        for d in self.devices:
            if d.get("name") == name:
                return d
        return None

    def add_device(self):
        DeviceDialog(self, None, on_save=self.refresh_devices)

    def edit_device(self):
        d = self._sel_dev()
        if d:
            DeviceDialog(self, d, on_save=self.refresh_devices)

    def del_device(self):
        d = self._sel_dev()
        if not d:
            return
        if messagebox.askyesno("删除设备", "从清单里删掉 %s ？（本地备份文件不动）" % d["name"]):
            SW.remove_device(d["name"])
            self.refresh_devices()

    def test_selected(self):
        d = self._sel_dev()
        if not d:
            return
        self.left_status.configure(text="测试 %s:%s …" % (d.get("host"), d.get("port") or 23))
        W.run_bg(self, lambda: SW.test_device(d),
                 lambda r: self.left_status.configure(text=("[OK] " if r[0] else "[失败] ") + str(r[1])[:160]),
                 lambda e: self.left_status.configure(text="测试出错: %s" % str(e)[:120]))

    # ============================================================ 连接 / 断开
    def connect_device(self):
        d = self._sel_dev()
        if not d:
            return
        if d.get("proto") == "ssh" and not SW.paramiko_available():
            messagebox.showwarning("SSH 不可用", "SSH 模式需要 paramiko：\n\npip install paramiko\n\n也可以把该设备协议改成 telnet（23）。")
        self.left_status.configure(text="正在连接 %s …" % d.get("host"))
        self.disconnect(silent=True)

        def job():
            c = SW.SwitchClient(d, timeout=10)
            c.connect()
            return c

        def ok(c):
            self.client = c
            self.cur_dev = d
            v = c.v.get("name", "?")
            self.conn_label.configure(text="已连接 %s · %s · 提示符 %s" % (d.get("name"), v, c.prompt or "?"))
            self.left_status.configure(text="已连接 %s" % d.get("host"))
            self.app.set_status("已连接交换机 %s" % d.get("name"))
            self.refresh_cmd_list()

        def err(e):
            self.left_status.configure(text="连接失败：%s" % str(e)[:160])
            messagebox.showerror("连接失败", str(e)[:400])

        W.run_bg(self, job, ok, err)

    def disconnect(self, silent=False):
        if self.client:
            try:
                self.client.close()
            except Exception:
                pass
        self.client = None
        self.cur_dev = None
        if not silent:
            self.conn_label.configure(text="未连接 —— 先在左边选中设备点「连接」")
            self.left_status.configure(text="已断开")

    def _need_client(self):
        if not self.client:
            messagebox.showinfo("提示", "先选中设备并点「连接」")
            return False
        return True

    # ============================================================ ① 一键体检
    def _tab_check(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  一键体检  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Button(bar, text="一键体检", style="Accent.TButton", command=self.run_check).pack(side="left")
        ttk.Button(bar, text="让 AI 解读", command=self.ai_explain).pack(side="left", padx=6)
        self.check_status = ttk.Label(bar, text="点「一键体检」：会依次跑 8 条常用命令并自动解读",
                                      style="Muted.TLabel")
        self.check_status.pack(side="left", padx=6)

        pane = ttk.Frame(tab)
        pane.pack(fill="both", expand=True, pady=(6, 0))
        left = ttk.Frame(pane)
        left.pack(side="left", fill="both", expand=True)
        right = ttk.Frame(pane)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))

        ttk.Label(left, text="体检摘要").pack(anchor="w")
        frame, self.sum_tree = W.make_tree(left, [("k", "项目", 90, "w"), ("v", "值", 380, "w")], height=10)
        frame.pack(fill="both", expand=True)

        ttk.Label(left, text="自动解读（规则）").pack(anchor="w", pady=(8, 0))
        frame2, self.find_tree = W.make_tree(left, [("lv", "级别", 60, "w"), ("t", "问题", 170, "w"),
                                                    ("d", "说明", 280, "w")], height=6)
        frame2.pack(fill="both", expand=True)
        self.find_tree.tag_configure("warn", foreground=W.WARN)
        self.find_tree.tag_configure("ok", foreground=W.ACCENT)
        self.find_tree.tag_configure("info", foreground=W.ACCENT2)

        ttk.Label(right, text="原始输出（选中上面某行会显示对应命令输出）").pack(anchor="w")
        f3, self.raw_text = W.scrolled_text(right, height=24)
        f3.pack(fill="both", expand=True)
        self.raw_keys = []

    def run_check(self):
        if not self._need_client():
            return
        self.check_status.configure(text="体检中…（8 条命令，约 20 秒）")

        def prog(i, n, cmd):
            self.after(0, lambda: self.check_status.configure(text="[%d/%d] %s" % (i + 1, n, cmd)))

        def job():
            return SW.health_check(self.client, progress=prog)

        def ok(res):
            self.outputs = res["outputs"]
            s = res["summary"]
            self.sum_tree.delete(*self.sum_tree.get_children())
            for k, v in (s.get("info") or {}).items():
                self.sum_tree.insert("", "end", values=(k, v or "—"))
            self.find_tree.delete(*self.find_tree.get_children())
            for f in s.get("findings") or []:
                self.find_tree.insert("", "end", values=(
                    {"warn": "⚠ 注意", "ok": "✔ 正常", "info": "ℹ 信息"}.get(f["level"], f["level"]),
                    f["title"], f.get("detail", "")), tags=(f["level"],))
            self.raw_keys = list(self.outputs.keys())
            W.set_text(self.raw_text, "\n".join("### %s\n%s" % (k, v[:4000]) for k, v in self.outputs.items())[:60000])
            self.check_status.configure(text="体检完成：%d 条命令，发现 %d 项提示 · 用「让 AI 解读」可要更细的分析" % (
                len(self.outputs), len(s.get("findings") or [])))
            self.app.set_status("交换机体检完成")

        W.run_bg(self, job, ok, lambda e: self.check_status.configure(text="体检失败: %s" % str(e)[:140]))

    def ai_explain(self):
        if not self.outputs:
            messagebox.showinfo("提示", "先点「一键体检」拿到输出")
            return
        cfg = ai.load_config()
        if not cfg:
            messagebox.showinfo("提示", "没配置 AI（去「AI 助手」页设置）")
            return
        blob = "\n".join("### %s\n%s" % (k, v[:3000]) for k, v in self.outputs.items())[:12000]
        prompt = ("下面是一台 %s 交换机的体检输出（命令原文+输出）。请用中文：\n"
                  "1) 用 3~5 行说清这台设备现在的状态；\n"
                  "2) 列出你现在就建议处理的问题（按优先级，给对应命令）；\n"
                  "3) 指出输出里你没看懂/信息不足的地方。\n\n%s") % (
            SW.VENDOR_LABEL.get((self.cur_dev or {}).get("vendor", "cisco"), "交换机"), blob)
        self.check_status.configure(text="AI 解读中…")

        def job():
            return ai.chat(cfg, [{"role": "system", "content": ai.SYSTEM_PROMPT},
                                 {"role": "user", "content": prompt}], stream=False, timeout=180)

        W.run_bg(self, job, self._show_ai, lambda e: self.check_status.configure(text="AI 解读失败: %s" % str(e)[:140]))

    def _show_ai(self, text):
        self.check_status.configure(text="AI 解读完成（见右侧原文区末尾）")
        W.append_text(self.raw_text, "\n\n===== AI 解读 =====\n" + (text or "（空）"))

    # ============================================================ ② 命令终端
    def _tab_cmd(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  命令终端  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="常用").pack(side="left")
        self.cmd_box = ttk.Combobox(bar, width=36, state="readonly")
        self.cmd_box.pack(side="left", padx=(4, 8))
        self.cmd_box.bind("<<ComboboxSelected>>", self._on_cmd_pick)

        bar2 = ttk.Frame(tab)
        bar2.pack(fill="x", pady=(6, 0))
        ttk.Label(bar2, text="命令").pack(side="left")
        self.cmd_entry = ttk.Entry(bar2)
        self.cmd_entry.pack(side="left", fill="x", expand=True, padx=(4, 6))
        self.cmd_entry.bind("<Return>", lambda e: self.send_cmd())
        ttk.Button(bar2, text="发送", style="Accent.TButton", command=self.send_cmd).pack(side="left")
        ttk.Button(bar2, text="清屏", command=lambda: W.set_text(self.cmd_out, "")).pack(side="left", padx=4)

        f, self.cmd_out = W.scrolled_text(tab, height=24)
        f.pack(fill="both", expand=True, pady=(6, 0))

    def refresh_cmd_list(self):
        v = (self.client.v if self.client else SW.VENDORS["cisco"])
        self.cmd_box["values"] = ["%s  →  %s" % (lab, cmd) for lab, cmd in v["cmds"]]
        self._cmd_pairs = list(v["cmds"])
        if self.cmd_box.current() < 0:
            self.cmd_box.current(0)

    def _on_cmd_pick(self, _e=None):
        idx = self.cmd_box.current()
        if 0 <= idx < len(getattr(self, "_cmd_pairs", [])):
            cmd = self._cmd_pairs[idx][1]
            self.cmd_entry.delete(0, "end")
            self.cmd_entry.insert(0, cmd)

    def send_cmd(self):
        if not self._need_client():
            return
        cmd = self.cmd_entry.get().strip()
        if not cmd:
            return
        W.append_text(self.cmd_out, "\n%s> %s\n" % (self.cur_dev.get("name", ""), cmd))
        self.cmd_entry.delete(0, "end")

        def ok(out):
            W.append_text(self.cmd_out, (out or "").strip() + "\n")

        W.run_bg(self, lambda: self.client.run(cmd, idle=0.8, maxtime=120), ok,
                 lambda e: W.append_text(self.cmd_out, "[错误] %s\n" % e))

    # ============================================================ ③ 配置 / 备份 / 对比
    def _tab_cfg(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  配置 · 备份 · 对比  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Button(bar, text="备份当前配置", style="Accent.TButton",
                   command=lambda: self.do_backup()).pack(side="left")
        ttk.Button(bar, text="查看当前配置", command=self.view_config).pack(side="left", padx=6)
        self.cfg_status = ttk.Label(bar, text="每次改配置前都会自动备份一份到本地", style="Muted.TLabel")
        self.cfg_status.pack(side="left", padx=6)

        # 改配置区
        box = ttk.LabelFrame(tab, text="修改配置（会自动备份 → 下发 → 再抓一次 → 出差异）", padding=8)
        box.pack(fill="x", pady=(8, 0))
        f, self.cfg_input = W.scrolled_text(box, height=4, readonly=False)
        f.pack(fill="x")
        row = ttk.Frame(box)
        row.pack(fill="x", pady=(6, 0))
        self.cfg_save = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="改完顺手保存（write memory / save）", variable=self.cfg_save).pack(side="left")
        ttk.Button(row, text="备份并应用", style="Accent.TButton", command=self.apply_cfg).pack(side="right")

        # 对比区
        cmp = ttk.Frame(tab)
        cmp.pack(fill="x", pady=(8, 0))
        ttk.Label(cmp, text="备份对比").pack(side="left")
        self.diff_a = ttk.Combobox(cmp, width=30, state="readonly")
        self.diff_a.pack(side="left", padx=(4, 4))
        ttk.Label(cmp, text="→").pack(side="left")
        self.diff_b = ttk.Combobox(cmp, width=30, state="readonly")
        self.diff_b.pack(side="left", padx=(4, 6))
        ttk.Button(cmp, text="刷新备份列表", command=self.refresh_backups).pack(side="left")
        ttk.Button(cmp, text="对比", style="Accent.TButton", command=self.do_diff).pack(side="left", padx=6)
        self.diff_stat = ttk.Label(cmp, text="", style="Muted.TLabel")
        self.diff_stat.pack(side="left", padx=6)

        f2, self.diff_text = W.scrolled_text(tab, height=16)
        f2.pack(fill="both", expand=True, pady=(6, 0))
        self.diff_text.tag_configure("add", foreground=W.ACCENT)
        self.diff_text.tag_configure("del", foreground=W.DANGER)
        self.diff_text.tag_configure("hunk", foreground=W.ACCENT2)

    # ---------- 备份
    def do_backup(self, silent=False):
        if not self._need_client():
            return
        self.cfg_status.configure(text="正在抓取 running-config …")

        def ok(res):
            path, text = res
            self.cfg_status.configure(text="已备份 → %s （%d 字节）" % (os.path.basename(path), len(text)))
            if not silent:
                messagebox.showinfo("备份完成", "已保存到：\n%s" % path)
            self.refresh_backups()

        W.run_bg(self, lambda: SW.backup_config(self.client), ok,
                 lambda e: self.cfg_status.configure(text="备份失败: %s" % str(e)[:140]))

    def refresh_backups(self):
        name = (self.cur_dev or {}).get("name")
        files = SW.list_backups(name) if name else SW.list_backups()
        names = [os.path.basename(f) for f in files]
        self._bk_files = files
        self.diff_a["values"] = names
        self.diff_b["values"] = names
        if len(names) >= 2:
            self.diff_a.set(names[1])
            self.diff_b.set(names[0])
        elif names:
            self.diff_b.set(names[0])

    def view_config(self):
        if not self._need_client():
            return
        self.cfg_status.configure(text="读取当前配置…")

        def ok(text):
            self.diff_text.configure(state="normal")
            self.diff_text.delete("1.0", "end")
            self.diff_text.insert("1.0", text or "(空)")
            self.diff_text.configure(state="disabled")
            self.cfg_status.configure(text="当前配置已显示在下面的文本框（%d 字符）" % len(text or ""))

        W.run_bg(self, lambda: self.client.run(self.client.v["show_run"], idle=1.0, maxtime=120), ok,
                 lambda e: self.cfg_status.configure(text="读取失败: %s" % str(e)[:140]))

    # ---------- 改配置
    def apply_cfg(self):
        if not self._need_client():
            return
        cmds = [c.strip() for c in self.cfg_input.get("1.0", "end").splitlines() if c.strip()]
        if not cmds:
            messagebox.showinfo("提示", "先在输入框里写要下发的配置（一行一条，比如 vlan 100）")
            return
        preview = "\n".join("  " + c for c in cmds[:12])
        if not messagebox.askyesno(
                "确认下发配置",
                "将向 %s 下发 %d 条配置：\n%s%s\n\n（会自动先备份 running-config）\n继续？" % (
                    self.cur_dev.get("name"), len(cmds), preview,
                    "\n  …" if len(cmds) > 12 else "")):
            return
        self.cfg_status.configure(text="正在备份 → 下发 → 复抓 → 对比 …")

        def job():
            return SW.apply_commands(self.client, cmds, save=bool(self.cfg_save.get()))

        def ok(res):
            self.cfg_status.configure(text="完成：+%d / -%d 行（备份 %s）" % (
                res["stats"]["added"], res["stats"]["removed"], os.path.basename(res["before"])))
            self._render_diff(res["diff"])
            self.diff_stat.configure(text="+%d 新增 / -%d 删除" % (res["stats"]["added"], res["stats"]["removed"]))
            self.refresh_backups()
            self.app.set_status("配置已下发，差异 %d 行" % (res["stats"]["added"] + res["stats"]["removed"]))

        W.run_bg(self, job, ok, lambda e: self.cfg_status.configure(text="下发失败: %s" % str(e)[:160]))

    # ---------- 对比
    def do_diff(self):
        a, b = self.diff_a.get(), self.diff_b.get()
        files = getattr(self, "_bk_files", [])
        pa = next((f for f in files if os.path.basename(f) == a), None)
        pb = next((f for f in files if os.path.basename(f) == b), None)
        if not pa or not pb:
            messagebox.showinfo("提示", "先「刷新备份列表」并选两个备份")
            return
        d = SW.diff_files(pa, pb)
        st = SW.diff_stats(d)
        self._render_diff(d)
        self.diff_stat.configure(text="+%d 新增 / -%d 删除" % (st["added"], st["removed"]))

    def _render_diff(self, diff):
        self.diff_text.configure(state="normal")
        self.diff_text.delete("1.0", "end")
        for ln in (diff or "").splitlines():
            if ln.startswith("+++") or ln.startswith("---"):
                tag = "hunk"
            elif ln.startswith("@@"):
                tag = "hunk"
            elif ln.startswith("+"):
                tag = "add"
            elif ln.startswith("-"):
                tag = "del"
            else:
                tag = None
            self.diff_text.insert("end", ln + "\n", tag)
        if not (diff or "").strip():
            self.diff_text.insert("end", "（两份配置没有差异）\n")
        self.diff_text.configure(state="disabled")
        self.diff_text.see("1.0")

    # ============================================================ 生命周期
    def on_show(self):
        if not self.devices:
            self.refresh_devices()
