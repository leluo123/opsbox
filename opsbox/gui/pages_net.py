# -*- coding: utf-8 -*-
"""opsbox GUI 网络页：连接信息 / 局域网设备 / DNS 检查(含测速) / 诊断修复 / Ping 测试"""
from __future__ import annotations

import os
import queue
import tkinter as tk
from tkinter import messagebox, ttk

from .. import dnscheck, netdiag, netinfo
from . import widgets as W
from .devtab import DevTab
from .pages_core import BasePage

PROBE_TARGET = "223.5.5.5"


def stat_text(st):
    sent = st.get("sent") or 0
    recv = st.get("recv") or 0
    lost = st.get("lost") or 0
    loss = st.get("loss_pct")
    if loss is None:
        loss = (lost * 100.0 / sent) if sent else 0.0
    parts = ["发送 %d" % sent, "接收 %d" % recv, "丢失 %d (%.0f%%)" % (lost, loss)]
    if st.get("min") is not None:
        parts.append("最短 %s ms" % st["min"])
    avg = st.get("avg")
    if avg is None and recv and st.get("sum"):
        avg = st["sum"] / recv
    if avg is not None:
        parts.append("平均 %.0f ms" % avg)
    if st.get("max") is not None:
        parts.append("最长 %s ms" % st["max"])
    return " · ".join(parts)


class NetworkPage(BasePage):
    title = "网络"

    def __init__(self, app):
        super().__init__(app)
        self.snap = None
        self.pinger = netinfo.LongPing()
        self._ping_q = queue.Queue()
        self.lan_devices = {}      # ip -> dict
        self.lan_rows = {}         # iid -> ip
        self.lan_long = None
        self.lan_long_ip = ""
        self._auto_on = False

        ttk.Label(self, text="网络", style="H1.TLabel").pack(anchor="w")
        ttk.Label(self, text="本机 IP · DNS 配置 · 上级/上上级节点 · 局域网设备 · DNS 检查/测速 · 诊断修复 · Ping · USB/蓝牙/ADB/串口",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 6))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.nb = nb
        self._tab_info(nb)
        self._tab_lan(nb)
        self._tab_dns(nb)
        self._tab_diag(nb)
        self._tab_ping(nb)
        self._tab_dev(nb)
        self.after(100, self._poll)

    # ============================================================ 连接信息
    def _tab_info(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  连接信息  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Button(bar, text="刷新", style="Accent.TButton", command=self.load_info).pack(side="left")
        ttk.Button(bar, text="探测上级 / 上上级节点", command=self.load_hops).pack(side="left", padx=8)
        ttk.Button(bar, text="扫描同网段设备 →", command=self.goto_lan).pack(side="left")
        self.info_status = ttk.Label(bar, text="", style="Muted.TLabel")
        self.info_status.pack(side="left", padx=8)

        cards = ttk.Frame(tab)
        cards.pack(fill="x", pady=10)
        self.node_cards = {}
        for i, (key, label) in enumerate([("ip", "本机 IP"), ("gw", "上级节点（网关）"),
                                          ("up", "上上级节点"), ("target", "探测目标")]):
            frame, value = W.card(cards, label, "—")
            frame.grid(row=0, column=i, sticky="nsew", padx=5)
            cards.columnconfigure(i, weight=1)
            self.node_cards[key] = value

        frame, self.adapter_tree = W.make_tree(tab, [
            ("name", "网卡", 150, "w"), ("ip", "IPv4 / 掩码", 190, "w"), ("gw", "网关", 130, "w"),
            ("dns", "DNS", 300, "w"), ("state", "状态", 70, "w")], height=8)
        frame.pack(fill="both", expand=True)
        ttk.Label(tab, text="上级节点 = 本机默认网关；上上级节点 = tracert 第 2 跳（运营商接入设备）",
                  style="Muted.TLabel").pack(anchor="w", pady=(6, 0))

    def load_info(self):
        self.info_status.configure(text="读取中…")
        W.run_bg(self, netinfo.snapshot, self.render_info,
                 lambda e: self.info_status.configure(text="读取失败: %s" % e))

    def render_info(self, snap):
        self.snap = snap
        self.adapter_tree.delete(*self.adapter_tree.get_children())
        primary = None
        for a in snap.get("adapters", []):
            self.adapter_tree.insert("", "end", values=(
                a["name"], ", ".join(a["ipv4"]) or "-", ", ".join(a["gateway"]) or "-",
                ", ".join(a["dns"]) or "-", "活动" if a["active"] else "未连接"))
            if a["active"] and primary is None:
                primary = a
        gw = netinfo.primary_gateway(snap)
        if primary:
            self.node_cards["ip"].configure(text=primary["ipv4"][0].split("/")[0])
        self.node_cards["gw"].configure(text=gw or "—")
        self.node_cards["target"].configure(text=PROBE_TARGET)
        self.info_status.configure(text="已刷新 %s" % ("" if gw else "（未发现默认网关）"))
        if gw and not self.ping_host.get().strip():
            self.ping_host.delete(0, "end")
            self.ping_host.insert(0, gw)
        if not self.lan_cidr.get().strip():
            cidr, _ip = netinfo.local_subnet(snap)
            if cidr:
                self.lan_cidr.delete(0, "end")
                self.lan_cidr.insert(0, cidr)
        self.app.ai_context = "本机IP: %s | 网关: %s | DNS: %s" % (
            primary["ipv4"][0].split("/")[0] if primary else "-", gw or "-",
            ", ".join(primary["dns"]) if primary else "-")

    def load_hops(self):
        self.info_status.configure(text="探测中（tracert，最多 6 跳，约 5-10 秒）…")

        def job():
            return netinfo.traceroute(PROBE_TARGET, max_hops=6, timeout_ms=600)

        W.run_bg(self, job, self.render_hops,
                 lambda e: self.info_status.configure(text="探测失败: %s" % e))

    def render_hops(self, res):
        self.node_cards["gw"].configure(text=res.get("gateway") or self.node_cards["gw"].cget("text"))
        self.node_cards["up"].configure(text=res.get("upstream") or "未探测到")
        hops = " → ".join(("%s" % (h["ip"] or "*")) for h in res.get("hops", []))
        self.info_status.configure(text="路径: " + hops if hops else "未得到跳点")
        self.app.ai_context += "\n上级节点: %s | 上上级节点: %s | 路径: %s" % (
            res.get("gateway"), res.get("upstream"), hops)

    def goto_lan(self):
        self.nb.select(1)
        self.scan_lan()

    # ============================================================ 局域网设备
    def _tab_lan(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  局域网设备  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="网段").pack(side="left")
        self.lan_cidr = ttk.Entry(bar, width=20)
        self.lan_cidr.pack(side="left", padx=(4, 8))
        self.lan_cidr.bind("<Return>", lambda e: self.scan_lan())
        ttk.Button(bar, text="扫描本网段", style="Accent.TButton", command=self.scan_lan).pack(side="left")
        self.lan_auto = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="自动刷新 (30s)", variable=self.lan_auto,
                        command=self._toggle_auto).pack(side="left", padx=8)
        self.lan_status = ttk.Label(bar, text="ping 扫描 + ARP + 端口指纹", style="Muted.TLabel")
        self.lan_status.pack(side="left", padx=8)

        frame, self.lan_tree = W.make_tree(tab, [
            ("ip", "IP", 110, "w"), ("host", "主机名", 170, "w"), ("mac", "MAC", 130, "w"),
            ("vendor", "厂商", 90, "w"), ("kind", "设备类型", 120, "w"),
            ("rtt", "延迟", 70, "e"), ("ports", "开放端口", 150, "w")], height=14)
        frame.pack(fill="both", expand=True, pady=8)
        self.lan_tree.tag_configure("alive", foreground=W.ACCENT)
        self.lan_tree.tag_configure("slow", foreground=W.WARN)
        self.lan_tree.tag_configure("dead", foreground=W.DANGER)

        btns = ttk.Frame(tab)
        btns.pack(fill="x")
        ttk.Button(btns, text="Ping 选中（手动 1 次）", command=lambda: self.lan_ping(1)).pack(side="left")
        ttk.Button(btns, text="短 Ping（4 次）", command=lambda: self.lan_ping(4)).pack(side="left", padx=6)
        ttk.Button(btns, text="长 Ping 开关（持续）", command=self.lan_long_toggle).pack(side="left")
        ttk.Button(btns, text="停止全部", style="Danger.TButton", command=self.lan_stop_all).pack(side="left", padx=6)
        self.lan_long_label = ttk.Label(btns, text="", style="Muted.TLabel")
        self.lan_long_label.pack(side="left", padx=8)

    def scan_lan(self):
        cidr = self.lan_cidr.get().strip()
        if not cidr:
            messagebox.showinfo("提示", "先填网段，比如 192.168.1.0/24")
            return
        self.lan_status.configure(text="扫描 %s 中…（ping 存活 → ARP → 端口指纹）" % cidr)
        self.lan_tree.delete(*self.lan_tree.get_children())
        self.lan_rows = {}
        self.lan_devices = {}

        def progress(done, total):
            self._ping_q.put(("lan_progress", "扫描 %s：%d / %d" % (cidr, done, total)))

        W.run_bg(self, lambda: netinfo.scan_lan(cidr, timeout_ms=600, threads=128, progress=progress),
                 self.show_lan, lambda e: self.lan_status.configure(text="扫描失败: %s" % e))

    def show_lan(self, res):
        self.lan_tree.delete(*self.lan_tree.get_children())
        self.lan_rows = {}
        self.lan_devices = {}
        for d in res["alive"]:
            self.lan_devices[d["ip"]] = d
            iid = self.lan_tree.insert("", "end", values=(
                d["ip"] + (" ★" if d.get("is_gateway") else ""), d["hostname"] or "-", d["mac"] or "-",
                d["vendor"] or "-", d["kind"], "-", ",".join(str(p) for p in d["ports"]) or "-"), tags=("alive",))
            self.lan_rows[iid] = d["ip"]
        self.lan_status.configure(text="%s：扫了 %d 个地址，发现 %d 台设备" % (
            res["cidr"], res["scanned"], len(res["alive"])))
        self.app.ai_context = "局域网 %s 存活 %d 台: %s" % (
            res["cidr"], len(res["alive"]),
            "; ".join("%s(%s,%s)" % (d["ip"], d["hostname"] or "-", d["kind"]) for d in res["alive"][:20]))
        self.app.set_status("局域网扫描完成：%d 台设备" % len(res["alive"]))

    def _lan_selected_ip(self):
        sel = self.lan_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "先在列表里选中一台设备")
            return ""
        return self.lan_rows.get(sel[0], "")

    def _set_lan_row(self, ip, text, tag=None):
        for iid, rip in self.lan_rows.items():
            if rip == ip:
                vals = list(self.lan_tree.item(iid, "values"))
                if len(vals) >= 6:
                    vals[5] = text
                    self.lan_tree.item(iid, values=vals, tags=(tag,) if tag else self.lan_tree.item(iid, "tags"))
                break

    def lan_ping(self, count):
        ip = self._lan_selected_ip()
        if not ip:
            return
        self._set_lan_row(ip, "…")
        W.run_bg(self, lambda: netinfo.ping_short(ip, count),
                 lambda st: self._on_lan_ping(ip, st),
                 lambda e: self._set_lan_row(ip, "失败", "dead"))

    def _on_lan_ping(self, ip, st):
        if st.get("recv"):
            rtt = st.get("avg") if st.get("avg") is not None else st.get("min")
            self._set_lan_row(ip, "%s ms" % rtt, "alive" if (rtt or 0) < 100 else "slow")
        else:
            self._set_lan_row(ip, "超时", "dead")

    def lan_long_toggle(self):
        ip = self._lan_selected_ip()
        if not ip:
            return
        if self.lan_long and self.lan_long.running:
            self.lan_long.stop()
            self.lan_long = None
            self.lan_long_label.configure(text="长 ping 已停止")
            self.lan_long_ip = ""
            return
        self.lan_long = netinfo.LongPing()
        self.lan_long_ip = ip
        ok = self.lan_long.start(ip,
                                 on_line=lambda line: None,
                                 on_stats=lambda st: self._ping_q.put(("lan_long", (ip, st))))
        if ok:
            self.lan_long_label.configure(text="长 ping %s 运行中…（再点一次停止）" % ip)

    def lan_stop_all(self):
        if self.lan_long:
            self.lan_long.stop()
            self.lan_long = None
        self.lan_long_label.configure(text="已停止全部长 ping")
        self._auto_on = False
        self.lan_auto.set(False)

    def _toggle_auto(self):
        self._auto_on = bool(self.lan_auto.get())
        if self._auto_on:
            self.lan_status.configure(text="自动刷新已开启（每 30 秒 ping 一遍已知设备）")
            self.after(1000, self._auto_tick)
        else:
            self.lan_status.configure(text="自动刷新已关闭")

    def _auto_tick(self):
        if not self._auto_on:
            return
        ips = list(self.lan_devices.keys())
        if ips:
            def job():
                from concurrent.futures import ThreadPoolExecutor
                from ..scanners import ping_once
                with ThreadPoolExecutor(max_workers=64) as pool:
                    return list(zip(ips, pool.map(lambda ip: ping_once(ip, 600), ips)))

            W.run_bg(self, job, self._apply_auto, lambda e: None)
        self.after(30000, self._auto_tick)

    def _apply_auto(self, result):
        for ip, ok in result:
            self._set_lan_row(ip, "在线" if ok else "离线", "alive" if ok else "dead")

    # ============================================================ DNS 检查
    def _tab_dns(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  DNS 检查  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="域名").pack(side="left")
        self.dns_domain = ttk.Combobox(bar, width=24, values=[
            "www.baidu.com", "www.qq.com", "github.com", "www.taobao.com", "www.microsoft.com"])
        self.dns_domain.insert(0, "www.baidu.com")
        self.dns_domain.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="检查 DNS 解析", style="Accent.TButton", command=self.run_dns).pack(side="left")
        ttk.Button(bar, text="DNS 测速排行", command=self.run_bench).pack(side="left", padx=6)
        ttk.Button(bar, text="刷新 DNS 缓存", command=self.flush_dns).pack(side="right")
        ttk.Button(bar, text="编辑 hosts", command=self.open_hosts).pack(side="right", padx=6)

        self.dns_summary = ttk.Label(tab, text="点「检查 DNS 解析」开始", style="Muted.TLabel")
        self.dns_summary.pack(anchor="w", pady=(8, 4))

        frame, self.dns_tree = W.make_tree(tab, [
            ("level", "级别", 80, "center"), ("title", "检查项", 230, "w"), ("detail", "详情", 620, "w")],
            height=16)
        frame.pack(fill="both", expand=True)

    def run_dns(self):
        domain = self.dns_domain.get().strip()
        if not domain:
            return
        self.dns_summary.configure(text="检查中: %s …" % domain)
        W.run_bg(self, lambda: dnscheck.diagnose(domain), self.render_dns,
                 lambda e: self.dns_summary.configure(text="检查失败: %s" % e))

    def render_dns(self, rep):
        self.dns_tree.delete(*self.dns_tree.get_children())
        order = {"fail": 0, "warn": 1, "ok": 2}
        for c in sorted(rep.get("checks", []), key=lambda x: order.get(x["level"], 3)):
            self.dns_tree.insert("", "end", values=(W.level_tag(c["level"]), c["title"], c.get("detail", "")))
        s = rep.get("summary", {})
        self.dns_summary.configure(text="%s · 系统 DNS: %s · 失败 %d 项，警告 %d 项" % (
            s.get("conclusion", ""), ", ".join(rep.get("system_dns") or []) or "未配置",
            s.get("fail", 0), s.get("warn", 0)))
        self.app.ai_context = dnscheck.report_lines(rep)
        self.app.set_status("DNS 检查完成")

    def run_bench(self):
        domain = self.dns_domain.get().strip() or "www.baidu.com"
        self.dns_summary.configure(text="正在给 %d 个公共 DNS 测速…" % len(dnscheck.BENCH_SERVERS))
        W.run_bg(self, lambda: dnscheck.benchmark_dns(domain), self.render_bench,
                 lambda e: self.dns_summary.configure(text="测速失败: %s" % e))

    def render_bench(self, rows):
        self.dns_tree.delete(*self.dns_tree.get_children())
        for i, r in enumerate(rows, 1):
            level = "ok" if r["ok"] else "fail"
            title = "%s  %s" % (r["name"], r["server"])
            if r["ok"]:
                detail = "%s ms · 解析 %s" % (r["ms"], ", ".join(r["answers"][:3]) or "无 A 记录")
            else:
                detail = "%s · %s" % (r["error"] or "无响应", r["ms"] or "")
            self.dns_tree.insert("", "end", values=(("#%d" % i), title, detail))
        best = next((r for r in rows if r["ok"]), None)
        if best:
            self.dns_summary.configure(text="最快的 DNS：%s（%s，%s ms）——可在「诊断修复」里一键改成它" % (
                best["name"], best["server"], best["ms"]))

    def flush_dns(self):
        def job():
            return dnscheck.flush_dns()

        def done(res):
            ok, out = res
            self.dns_summary.configure(text="DNS 缓存已刷新" if ok else "刷新失败: " + out[:120])

        W.run_bg(self, job, done)

    def open_hosts(self):
        try:
            os.startfile(dnscheck.HOSTS_PATH)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("打开失败", str(exc))

    # ============================================================ 诊断修复
    def _tab_diag(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  诊断修复  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Button(bar, text="一键分层诊断", style="Accent.TButton", command=self.run_chain).pack(side="left")
        self.diag_status = ttk.Label(bar, text="证据链：网关 → 公网 TCP 443 → DNS → HTTPS",
                                     style="Muted.TLabel")
        self.diag_status.pack(side="left", padx=10)

        frame, self.diag_tree = W.make_tree(tab, [
            ("step", "层", 180, "w"), ("status", "结果", 70, "center"), ("detail", "观测", 560, "w")],
            height=7)
        frame.pack(fill="both", expand=True, pady=(8, 4))

        self.diag_conclusion = ttk.Label(tab, text="", style="TLabel")
        self.diag_conclusion.pack(anchor="w", pady=(4, 2))
        self.diag_advice = ttk.Label(tab, text="", style="Muted.TLabel", justify="left")
        self.diag_advice.pack(anchor="w", pady=(0, 8))

        ttk.Label(tab, text="修复动作（照 aicbbuu/aicbbuu-network-tools 的 netfix 设计：先看说明，再确认命令）",
                  style="Muted.TLabel").pack(anchor="w")
        grid = ttk.Frame(tab)
        grid.pack(fill="x", pady=4)
        for i, fix in enumerate(netdiag.FIXES):
            ttk.Button(grid, text=fix["title"], command=lambda k=fix["key"]: self.run_fix(k)).grid(
                row=i // 4, column=i % 4, sticky="ew", padx=3, pady=3)
        for c in range(4):
            grid.columnconfigure(c, weight=1)

        frame2, self.diag_out = W.scrolled_text(tab, height=9)
        frame2.pack(fill="both", expand=True, pady=(4, 0))

    def run_chain(self):
        self.diag_status.configure(text="诊断中…（约 5-15 秒）")
        for iid in self.diag_tree.get_children():
            self.diag_tree.delete(iid)
        W.run_bg(self, netdiag.chain_diagnose, self.render_chain,
                 lambda e: self.diag_status.configure(text="诊断失败: %s" % e))

    def render_chain(self, res):
        for s in res["steps"]:
            mark = {"ok": "✓ OK", "bad": "✗ 异常", "unknown": "? 未知"}.get(s["status"], s["status"])
            self.diag_tree.insert("", "end", values=(s["name"], mark, s["detail"]))
        self.diag_conclusion.configure(text="结论：" + res["conclusion"])
        self.diag_advice.configure(text=("建议：" + "；".join(res["advice"])) if res["advice"] else "")
        self.diag_status.configure(text="诊断完成 ✓" if res["ok"] else "发现问题：%s" % (res.get("broken") or ""))
        W.set_text(self.diag_out, "\n".join(
            "%s %s - %s" % (s["status"], s["name"], s["detail"]) for s in res["steps"]))
        self.app.ai_context = "网络诊断: " + res["conclusion"] + " | " + "；".join(res["advice"])

    def run_fix(self, key):
        fix = netdiag.FIX_BY_KEY[key]
        cmds = netdiag.fix_commands(fix)
        text = "将要执行：\n" + "\n".join("  " + " ".join(c) for c in cmds)
        text += "\n\n作用：" + fix["summary"] + "\n影响：" + fix["effect"]
        if fix.get("offline"):
            text += "\n\n⚠ 执行期间会断网"
        if fix.get("reboot"):
            text += "\n⚠ 需要重启后生效"
        if fix["risk"] == "high":
            text += "\n⚠⚠ 高风险操作"
        if fix.get("note"):
            text += "\n\n提示：" + fix["note"]
        if not messagebox.askyesno("确认执行", text):
            return
        self.diag_status.configure(text="执行 %s …" % fix["title"])
        W.run_bg(self, lambda: netdiag.run_fix(key), self._show_fix, lambda e: self._show_fix((False, str(e))))

    def _show_fix(self, res):
        ok, out = res
        W.set_text(self.diag_out, ("[成功] " if ok else "[失败] ") + (out or ""))
        self.diag_status.configure(text="修复完成" if ok else "修复失败")

    # ============================================================ Ping
    def _tab_ping(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="  Ping 测试  ")

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        ttk.Label(bar, text="目标").pack(side="left")
        self.ping_host = ttk.Combobox(bar, width=26, values=["223.5.5.5", "114.114.114.114", "www.baidu.com"])
        self.ping_host.insert(0, "223.5.5.5")
        self.ping_host.pack(side="left", padx=(4, 8))
        ttk.Button(bar, text="短 ping（4 次）", style="Accent.TButton",
                   command=self.ping_short).pack(side="left")
        ttk.Button(bar, text="长 ping（持续）", command=self.ping_long).pack(side="left", padx=6)
        ttk.Button(bar, text="停止", style="Danger.TButton", command=self.ping_stop).pack(side="left")

        self.ping_stats = ttk.Label(tab, text="就绪", style="Muted.TLabel")
        self.ping_stats.pack(anchor="w", pady=(8, 4))

        frame, self.ping_out = W.scrolled_text(tab, height=18)
        frame.pack(fill="both", expand=True)

    def ping_short(self):
        host = self.ping_host.get().strip()
        if not host:
            return
        self.ping_stats.configure(text="短 ping 执行中…")
        W.set_text(self.ping_out, "")
        W.run_bg(self, lambda: netinfo.ping_short(host, 4), self.show_ping_short,
                 lambda e: self.ping_stats.configure(text="失败: %s" % e))

    def show_ping_short(self, stats):
        W.set_text(self.ping_out, stats.get("output", "").rstrip())
        self.ping_stats.configure(text="短 ping %s · %s" % (stats.get("host"), stat_text(stats)))

    def ping_long(self):
        host = self.ping_host.get().strip()
        if not host:
            return
        if self.pinger.running:
            return
        W.set_text(self.ping_out, "")
        self.ping_stats.configure(text="长 ping 运行中…（点「停止」结束）")
        self.pinger.start(host,
                          on_line=lambda line: self._ping_q.put(("line", line)),
                          on_stats=lambda st: self._ping_q.put(("stats", st)))

    def ping_stop(self):
        if self.pinger.running:
            self.pinger.stop()
            self.ping_stats.configure(text="长 ping 已停止")
        else:
            self.ping_stats.configure(text="当前没有运行中的长 ping")

    # ---------------------------------------------------------------- 队列轮询
    def _poll(self):
        try:
            while True:
                kind, payload = self._ping_q.get_nowait()
                if kind == "line":
                    W.append_text(self.ping_out, payload + "\n")
                elif kind == "stats":
                    self.ping_stats.configure(text="长 ping %s · %s" % (payload.get("host"), stat_text(payload)))
                elif kind == "lan_progress":
                    self.lan_status.configure(text=payload)
                elif kind == "lan_long":
                    ip, st = payload
                    avg = (st.get("sum", 0) / st["recv"]) if st.get("recv") else None
                    if avg is not None:
                        self._set_lan_row(ip, "%.0f ms" % avg, "alive" if avg < 100 else "slow")
                    else:
                        self._set_lan_row(ip, "超时", "dead")
                    self.lan_long_label.configure(text="长 ping %s · 发送 %d 收到 %d 丢 %d" % (
                        ip, st.get("sent", 0), st.get("recv", 0), st.get("lost", 0)))
        except queue.Empty:
            pass
        self.after(100, self._poll)

    # ---------------------------------------------------------------- 生命周期
    # ============================================================ 外设 / ADB / 串口
    def _tab_dev(self, nb):
        tab = ttk.Frame(nb, padding=0)
        nb.add(tab, text="  外设 / ADB / 串口  ")
        self.dev_tab = DevTab(tab, self)
        self.dev_tab.pack(fill="both", expand=True)

    def on_show(self):
        if self.snap is None:
            self.load_info()
