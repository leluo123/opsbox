# -*- coding: utf-8 -*-
"""opsbox GUI · 外设与调试（挂在网络页）：USB 设备 / 蓝牙 / 无线 ADB / 串口调试"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from .. import netdev
from ..util import decode_bytes
from . import widgets as W

BAUDS = ["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"]


class DevTab(ttk.Frame):
    """网络页里的「外设/ADB/串口」大标签：里面再分 4 个子页"""

    def __init__(self, parent, page):
        super().__init__(parent)
        self.page = page
        self.app = page.app
        self._serial = None

        sub = ttk.Notebook(self)
        sub.pack(fill="both", expand=True)
        self.sub = sub
        self._usb_tab(sub)
        self._bt_tab(sub)
        self._adb_tab(sub)
        self._com_tab(sub)
        self.after(150, self._poll_serial)

    # ============================================================ USB
    def _usb_tab(self, sub):
        tab = ttk.Frame(sub, padding=10)
        sub.add(tab, text="  USB 设备  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.usb_summary = ttk.Label(bar, text="点「刷新」枚举当前已连接的 USB 设备", style="Muted.TLabel")
        self.usb_summary.pack(side="left")
        ttk.Button(bar, text="刷新", style="Accent.TButton", command=self.refresh_usb).pack(side="right")

        frame, self.usb_tree = W.make_tree(tab, [
            ("name", "设备", 300, "w"), ("kind", "类别", 90, "w"), ("vid", "VID:PID", 110, "center"),
            ("n", "数量", 50, "center"), ("status", "状态", 80, "w"), ("inst", "实例 ID", 470, "w")], height=18)
        frame.pack(fill="both", expand=True, pady=(8, 0))

    def refresh_usb(self):
        self.usb_summary.configure(text="正在枚举 USB 设备…")
        W.run_bg(self.page, netdev.usb_devices, self._show_usb,
                 lambda e: self.usb_summary.configure(text="枚举失败: %s" % str(e)[:160]))

    def _show_usb(self, items):
        t = self.usb_tree
        t.delete(*t.get_children())
        for d in items:
            t.insert("", "end", values=(d["name"], d["kind"], d["vidpid"] or "—",
                                        "×%d" % d.get("count", 1), d["status"], d["instance"]))
        self.usb_summary.configure(text=netdev.usb_summary(items) + "  ·  pnputil 枚举，已合并同名接口")

    # ============================================================ 蓝牙
    def _bt_tab(self, sub):
        tab = ttk.Frame(sub, padding=10)
        sub.add(tab, text="  蓝牙  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.bt_summary = ttk.Label(bar, text="点「刷新」", style="Muted.TLabel")
        self.bt_summary.pack(side="left")
        ttk.Button(bar, text="打开蓝牙设置", command=self.open_bt_settings).pack(side="right", padx=(6, 0))
        ttk.Button(bar, text="重启蓝牙服务", command=self.restart_bt).pack(side="right")
        ttk.Button(bar, text="刷新", style="Accent.TButton", command=self.refresh_bt).pack(side="right", padx=6)

        frame, self.bt_tree = W.make_tree(tab, [
            ("name", "蓝牙设备", 380, "w"), ("status", "状态", 80, "w"), ("inst", "实例 ID", 520, "w")], height=18)
        frame.pack(fill="both", expand=True, pady=(8, 0))

    def refresh_bt(self):
        self.bt_summary.configure(text="正在查询蓝牙…")
        W.run_bg(self.page, netdev.bluetooth_info, self._show_bt,
                 lambda e: self.bt_summary.configure(text="查询失败: %s" % str(e)[:160]))

    def _show_bt(self, info):
        t = self.bt_tree
        t.delete(*t.get_children())
        for d in info.get("devices", []):
            t.insert("", "end", values=(d.get("name", ""), d.get("status", ""), d.get("instance", "")))
        self.bt_summary.configure(text=netdev.bluetooth_summary(info))

    def open_bt_settings(self):
        if not netdev.open_bluetooth_settings():
            messagebox.showinfo("提示", "打不开系统蓝牙设置")

    def restart_bt(self):
        if not messagebox.askyesno("重启蓝牙服务", "会短暂断开所有蓝牙设备（耳机/键鼠等），继续？"):
            return
        self.bt_summary.configure(text="正在重启 bthserv …")
        W.run_bg(self.page, netdev.restart_bluetooth_service, self._after_restart_bt,
                 lambda e: self.bt_summary.configure(text="重启失败: %s" % str(e)[:160]))

    def _after_restart_bt(self, res):
        rc, out = res
        if rc == 0:
            self.bt_summary.configure(text="bthserv 已重启：%s" % " ".join(out.split())[:80])
            self.refresh_bt()
        else:
            self.bt_summary.configure(text="重启失败（需要管理员）：%s" % " ".join(out.split())[:120])

    # ============================================================ 无线 ADB
    def _adb_tab(self, sub):
        tab = ttk.Frame(sub, padding=10)
        sub.add(tab, text="  无线 ADB  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.adb_summary = ttk.Label(bar, text="点「刷新设备」", style="Muted.TLabel")
        self.adb_summary.pack(side="left")
        ttk.Button(bar, text="刷新设备", style="Accent.TButton", command=self.refresh_adb).pack(side="right")
        ttk.Button(bar, text="搜索局域网 5555", command=self.scan_adb_lan).pack(side="right", padx=6)

        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="手机地址").pack(side="left")
        self.adb_addr = ttk.Entry(row, width=26)
        self.adb_addr.pack(side="left", padx=(6, 8))
        ttk.Button(row, text="连接", style="Accent.TButton", command=self.adb_do_connect).pack(side="left")
        ttk.Button(row, text="断开", command=self.adb_do_disconnect).pack(side="left", padx=6)
        ttk.Label(row, text="例: 192.168.1.50:5555（Android 11+：设置 → 开发者选项 → 无线调试 里的 IP:端口）",
                  style="Muted.TLabel").pack(side="left", padx=8)

        frame, self.adb_tree = W.make_tree(tab, [
            ("serial", "序列号", 190, "w"), ("state", "状态", 90, "w"), ("model", "型号", 140, "w"),
            ("product", "product", 140, "w"), ("device", "device", 120, "w"), ("tid", "transport", 80, "center")],
            height=8)
        frame.pack(fill="both", expand=True, pady=(8, 0))

        f2, self.adb_log = W.scrolled_text(tab, height=5)
        f2.pack(fill="x", pady=(6, 0))

    def refresh_adb(self):
        adb = netdev.find_adb()
        if not adb:
            self.adb_summary.configure(text="未找到 adb.exe：装 Android platform-tools 并把目录加进 PATH")
            W.set_text(self.adb_log, "找不到 adb")
            return
        self.adb_summary.configure(text="adb: %s · 查询中…" % adb)
        W.run_bg(self.page, netdev.adb_devices, self._show_adb,
                 lambda e: self.adb_summary.configure(text="查询失败: %s" % str(e)[:160]))

    def _show_adb(self, res):
        items, raw = res
        t = self.adb_tree
        t.delete(*t.get_children())
        for d in items:
            t.insert("", "end", values=(d["serial"], d["state"], d["model"], d["product"],
                                        d["device"], d["transport"]))
        tip = "" if items else "（无设备：手机开无线调试后点「连接」，或 USB 连上后 adb tcpip 5555）"
        self.adb_summary.configure(text="adb: %s · 设备 %d 台 %s" % (netdev.find_adb() or "?", len(items), tip))
        W.set_text(self.adb_log, raw or "")

    def adb_do_connect(self):
        addr = self.adb_addr.get().strip()
        if not addr:
            messagebox.showinfo("提示", "先填手机地址（IP:端口，无线调试页面里那个）")
            return
        self.adb_summary.configure(text="正在连接 %s …" % addr)
        W.run_bg(self.page, lambda: netdev.adb_connect(addr), self._after_adb,
                 lambda e: self.adb_summary.configure(text="连接失败: %s" % str(e)[:160]))

    def adb_do_disconnect(self):
        addr = self.adb_addr.get().strip()
        W.run_bg(self.page, lambda: netdev.adb_disconnect(addr), self._after_adb,
                 lambda e: self.adb_summary.configure(text="断开失败: %s" % str(e)[:160]))

    def _after_adb(self, res):
        rc, out, addr = res
        first = (out.splitlines() or ["(无输出)"])[0][:100]
        self.adb_summary.configure(text="adb → %s（exit %s）" % (first, rc))
        W.set_text(self.adb_log, "[adb] exit=%s\n%s" % (rc, out))
        self.refresh_adb()

    def scan_adb_lan(self):
        self.adb_summary.configure(text="扫描局域网 5555 端口（约几秒）…")

        def done(res):
            found = res["found"]
            self.adb_summary.configure(text="%s · 扫 %d 台 · 5555 开放 %d 台%s" % (
                res["cidr"], res["scanned"], len(found), ("：" + ", ".join(found)) if found else ""))
            W.set_text(self.adb_log, "[lan 5555] %s\n%s" % (res["cidr"], "\n".join(found) or "没有发现"))
            if found:
                self.adb_addr.delete(0, "end")
                self.adb_addr.insert(0, found[0] + ":5555")

        W.run_bg(self.page, netdev.lan_adb_scan, done,
                 lambda e: self.adb_summary.configure(text="扫描失败: %s" % str(e)[:160]))

    # ============================================================ 串口调试
    def _com_tab(self, sub):
        tab = ttk.Frame(sub, padding=10)
        sub.add(tab, text="  串口调试  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="串口").pack(side="left")
        self.com_box = ttk.Combobox(bar, width=30, state="readonly")
        self.com_box.pack(side="left", padx=(4, 8))
        ttk.Label(bar, text="波特率").pack(side="left")
        self.baud_box = ttk.Combobox(bar, width=9, values=BAUDS, state="readonly")
        self.baud_box.set("115200")
        self.baud_box.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="刷新串口", command=self.refresh_ports).pack(side="left")
        ttk.Button(bar, text="打开", style="Accent.TButton", command=self.open_port).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="关闭", command=self.close_port).pack(side="left", padx=6)
        self.com_state = ttk.Label(bar, text="未打开", style="Muted.TLabel")
        self.com_state.pack(side="right")

        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="发送").pack(side="left")
        self.com_send = ttk.Entry(row, width=50)
        self.com_send.pack(side="left", padx=(6, 8), fill="x", expand=True)
        self.com_send.bind("<Return>", lambda e: self.send_com())
        self.com_nl = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="自动加 \\r\\n", variable=self.com_nl).pack(side="left")
        ttk.Button(row, text="发送", command=self.send_com).pack(side="left", padx=6)
        ttk.Button(row, text="清空接收", command=self.clear_com).pack(side="left")

        frame, self.com_recv = W.scrolled_text(tab, height=16)
        frame.pack(fill="both", expand=True, pady=(8, 0))

    def refresh_ports(self):
        self.com_state.configure(text="枚举串口…")

        def done(rows):
            self._ports = rows
            vals = [("%s   %s" % (r["port"], r["friendly"][:34]) if r["friendly"] else r["port"]) for r in rows]
            self.com_box["values"] = vals
            if vals and (not self.com_box.get() or self.com_box.get() not in vals):
                self.com_box.current(0)
            self.com_state.configure(text="发现 %d 个串口" % len(rows) if rows else "没发现串口（注册表 SERIALCOMM 为空）")

        W.run_bg(self.page, netdev.serial_ports, done,
                 lambda e: self.com_state.configure(text="枚举串口失败: %s" % str(e)[:120]))

    def _sel_port(self):
        v = self.com_box.get().strip()
        return v.split()[0] if v else ""

    def open_port(self):
        port = self._sel_port()
        if not port:
            messagebox.showinfo("提示", "还没选串口（先点「刷新串口」）")
            return
        self.close_port()
        try:
            sp = netdev.SerialPort(port, int(self.baud_box.get() or 115200))
            sp.open()
            self._serial = sp
            self.com_state.configure(text="已打开 %s @ %s 8N1" % (port, self.baud_box.get()))
            self.app.set_status("串口已打开: %s @ %s" % (port, self.baud_box.get()))
        except Exception as exc:  # noqa: BLE001
            self.com_state.configure(text="打开失败: %s" % str(exc)[:100])
            messagebox.showerror("串口打开失败", str(exc))

    def close_port(self):
        if self._serial:
            try:
                self._serial.close()
            except Exception:
                pass
        self._serial = None
        self.com_state.configure(text="未打开")

    def send_com(self):
        sp = self._serial
        if not sp or not sp.is_open:
            messagebox.showinfo("提示", "先点「打开」")
            return
        text = self.com_send.get()
        if not text:
            return
        data = text.encode("utf-8") + (b"\r\n" if self.com_nl.get() else b"")
        try:
            sp.write(data)
        except Exception as exc:  # noqa: BLE001
            self.com_state.configure(text="写失败: %s" % str(exc)[:100])
            return
        W.append_text(self.com_recv, "→ %s\n" % text)
        self.com_send.delete(0, "end")

    def clear_com(self):
        W.set_text(self.com_recv, "")

    def _poll_serial(self):
        try:
            sp = self._serial
            if sp is not None and sp.is_open:
                data = sp.read(4096)
                if data:
                    W.append_text(self.com_recv, decode_bytes(data))
        except Exception:
            pass
        self.after(120, self._poll_serial)
