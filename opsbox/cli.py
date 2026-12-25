# -*- coding: utf-8 -*-
"""opsbox · 命令行入口：参数解析 + 子命令分发 + 交互 shell / 批处理"""
from __future__ import annotations

import argparse
import os
import shlex
import sys
import traceback

from . import fileops, scanners, shellrun, sysinfo
from .util import (APP_NAME, BANNER, C, UI, VERSION, enable_ansi, init_color, setup_stdio)


# ================================================================== 执行类：cmd / ps / run / shell
def cmd_cmd(args, ui):
    command = " ".join(args.command).strip()
    if not command:
        ui.err("用法: opsbox cmd \"dir C:\\\"")
        return 2
    if args.stream and not ui.as_json:
        rc, out, elapsed = shellrun.run_cmd(command, timeout=args.timeout, cwd=args.cwd, stream=True)
        ui.write("[exit=%d | %.2fs]" % (rc, elapsed))
        return rc
    rc, out, elapsed = shellrun.run_cmd(command, timeout=args.timeout, cwd=args.cwd)
    _emit_exec(ui, "cmd", command, rc, out, elapsed)
    return rc


def cmd_ps(args, ui):
    script = " ".join(args.command).strip()
    if not script:
        ui.err("用法: opsbox ps \"Get-Process | Select -First 5\"")
        return 2
    if args.stream and not ui.as_json:
        rc, out, elapsed = shellrun.run_ps(script, prefer_pwsh=args.pwsh, timeout=args.timeout,
                                           cwd=args.cwd, stream=True)
        ui.write("[exit=%d | %.2fs]" % (rc, elapsed))
        return rc
    rc, out, elapsed = shellrun.run_ps(script, prefer_pwsh=args.pwsh, timeout=args.timeout, cwd=args.cwd)
    _emit_exec(ui, "powershell", script, rc, out, elapsed)
    return rc


def cmd_run(args, ui):
    argv = list(args.program)
    if not argv:
        ui.err("用法: opsbox run <可执行文件> [参数...]")
        return 2
    rc, out, elapsed = shellrun.run_program(argv, timeout=args.timeout, cwd=args.cwd, stream=bool(args.stream and not ui.as_json))
    if args.stream and not ui.as_json:
        ui.write("[exit=%d | %.2fs]" % (rc, elapsed))
        return rc
    _emit_exec(ui, "run", " ".join(argv), rc, out, elapsed)
    return rc


def _emit_exec(ui, kind, command, rc, out, elapsed):
    if ui.as_json:
        ui.emit_json({"kind": kind, "command": command, "returncode": rc,
                      "elapsed_sec": round(elapsed, 3), "output": out})
        return
    if out:
        sys.stdout.write(out if out.endswith("\n") else out + "\n")
        ui.buffer.append(out)
    color = C.GREEN if rc == 0 else C.RED
    tag = "%s[exit=%d]%s 用时 %.2fs" % (color, rc, C.RESET, elapsed) if C.enabled else "[exit=%d] 用时 %.2fs" % (rc, elapsed)
    ui.write(tag)


# ================================================================== 运维工具 / AI / GUI
def cmd_gui(args, ui):
    """启动图形界面（tkinter）"""
    try:
        from .gui.app import main as gui_main
    except Exception as exc:  # noqa: BLE001
        ui.err("无法启动图形界面: %s" % exc)
        return 1
    return gui_main() or 0


def cmd_clean(args, ui):
    """C 盘清理扫描 / 清理"""
    from . import cleanup
    from .util import human_size

    res = cleanup.scan()
    total = sum(c["bytes"] for c in res)

    if args.clean:
        targets = [c for c in res if c["safe"] and c["bytes"] > 0 and (c["default"] or args.all)]
        if not targets:
            ui.write("没有可清理的项目")
            return 0
        if not args.yes:
            try:
                ans = input("将清理 %d 个分类，约 %s，确认？(y/N) " % (
                    len(targets), human_size(sum(c["bytes"] for c in targets))))
            except EOFError:
                ans = "n"
            if ans.strip().lower() not in ("y", "yes"):
                ui.write("已取消")
                return 0
        out = cleanup.clean([c["id"] for c in targets])
        if ui.as_json:
            ui.emit_json({"freed": out["freed"], "deleted": out["deleted"], "skipped": out["skipped"],
                          "cats": out["cats"]})
        else:
            ui.ok("清理完成：释放 %s，删除 %d 个文件，跳过 %d 个（占用/权限）" % (
                human_size(out["freed"]), out["deleted"], out["skipped"]))
            if out["errors"]:
                ui.warn("部分文件未能删除（前 3 条）: %s" % "; ".join(out["errors"][:3]))
        return 0

    if ui.as_json:
        ui.emit_json({"total": total, "categories": res})
        return 0
    rows = [[c["id"], c["name"], human_size(c["bytes"]) if c["bytes"] else "-", c["files"],
             "安全" if c["safe"] else "谨慎", "★" if c["default"] else ""] for c in res if args.all or c["bytes"] > 0]
    ui.table(["id", "分类", "大小", "文件数", "安全", "默认"], rows,
             aligns=["left", "left", "right", "right", "center", "center"])
    ui.write("合计可清理 %s · `opsbox clean --clean` 清理默认安全项，`--clean --all` 含全部安全项" % human_size(total))
    return 0


def cmd_dnsdiag(args, ui):
    from . import dnscheck
    rep = dnscheck.diagnose(args.domain, with_public=not args.no_public)
    if ui.as_json:
        ui.emit_json(rep)
    else:
        ui.write(dnscheck.report_lines(rep))
        s = rep.get("summary", {})
        ui.write("")
        ui.write("%s（失败 %d 项，警告 %d 项）" % (s.get("conclusion", ""), s.get("fail", 0), s.get("warn", 0)))
    return 0


def cmd_startup(args, ui):
    from . import startup
    if args.action == "list":
        items = startup.list_items()
        if ui.as_json:
            ui.emit_json({"count": len(items), "items": items})
            return 0
        rows = [["启用" if i["enabled"] else "已禁用", i["name"], (i["command"] or "")[:56],
                 i["source"], i["id"]] for i in items]
        ui.table(["状态", "名称", "命令", "来源", "ID"], rows)
        ui.write("共 %d 项 · 操作用 ID：opsbox startup disable|enable|delete <ID>" % len(items))
        return 0
    if not args.id:
        ui.err("需要 ID：先 `opsbox startup` 看列表")
        return 1
    func = {"disable": startup.disable, "enable": startup.enable, "delete": startup.delete}[args.action]
    ok, msg = func(args.id)
    if ui.as_json:
        ui.emit_json({"ok": ok, "message": msg})
    elif ok:
        ui.ok(msg)
    else:
        ui.err(msg)
    return 0 if ok else 1


def cmd_ai(args, ui):
    from . import ai
    cfg = ai.load_config()
    if args.status or not args.prompt:
        if not cfg:
            ui.err("未找到 AI 配置：可设置 OPSBOX_AI_BASE / OPSBOX_AI_KEY 环境变量，或在 GUI 的「AI 设置」里填写")
            return 1
        data = {"provider": cfg.get("provider"), "source": cfg.get("source"), "base_url": cfg.get("base_url"),
                "model": cfg.get("model"), "models": cfg.get("models", [])}
        if ui.as_json:
            ui.emit_json(data)
        else:
            ui.write("provider : %s   (来源: %s)" % (data["provider"], data["source"]))
            ui.write("base_url : %s" % data["base_url"])
            ui.write("model    : %s" % data["model"])
            ui.write("models   : %s" % ", ".join(data["models"][:10]))
        return 0

    if not cfg:
        ui.err("未找到 AI 配置")
        return 1
    prompt = " ".join(args.prompt)
    if args.context:
        prompt += "\n\n" + ai.system_context()
    messages = [{"role": "system", "content": ai.SYSTEM_PROMPT},
                {"role": "user", "content": prompt}]
    try:
        answer = ai.chat(cfg, messages, model=args.model or cfg.get("model"), stream=False, timeout=180)
    except ai.AIError as exc:
        ui.err("AI 调用失败: %s" % exc)
        return 1
    if ui.as_json:
        ui.emit_json({"answer": answer, "model": args.model or cfg.get("model")})
    else:
        ui.write(answer)
    return 0


def cmd_agent(args, ui):
    """Agent 模式（pi agent 式工具循环）"""
    from . import agent as agent_mod, ai
    cfg = ai.load_config()
    if not cfg:
        ui.err("未找到 AI 配置：可设置 OPSBOX_AI_BASE / OPSBOX_AI_KEY 环境变量，或在 GUI 的「AI 设置」里填写")
        return 1
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        ui.err('用法: opsbox agent "<你的任务>"')
        return 1
    if args.context:
        prompt += "\n\n" + ai.system_context()

    def on_event(kind, *payload):
        if kind == "tool_call":
            ui.write("  🔧 %s %s" % (payload[0], (payload[1] or "")[:200]))
        elif kind == "tool_result":
            flat = " ".join(str(payload[1]).split())
            ui.write("     ↳ " + flat[:300])
        elif kind == "note":
            ui.write("  · " + str(payload[0])[:500])

    try:
        final, _hist = agent_mod.run_agent(cfg, [{"role": "user", "content": prompt}],
                                           on_event=on_event, model=args.model,
                                           max_steps=args.max_steps)
    except ai.AIError as exc:
        ui.err("Agent 调用失败: %s" % exc)
        return 1
    if ui.as_json:
        ui.emit_json({"answer": final, "model": args.model or cfg.get("model")})
    else:
        ui.write("\n" + final)
    return 0

# ---------------------------------------------------------------- 外设 / 调试
def cmd_usb(args, ui):
    from . import netdev
    items = netdev.usb_devices()
    if ui.as_json:
        ui.emit_json({"summary": netdev.usb_summary(items), "devices": items})
        return 0
    ui.write(netdev.usb_summary(items))
    for d in items:
        ui.write("  %-10s %-42s %-10s x%-2d %s" % (
            d["kind"], d["name"][:42], d["vidpid"] or "-", d.get("count", 1), d["status"]))
    return 0


def cmd_bt(args, ui):
    from . import netdev
    info = netdev.bluetooth_info()
    if ui.as_json:
        ui.emit_json(info)
        return 0
    ui.write(netdev.bluetooth_summary(info))
    for d in info.get("devices", []):
        ui.write("  %-46s %s" % (d.get("name", "")[:46], d.get("status", "")))
    return 0


def cmd_adb(args, ui):
    from . import netdev
    act = args.action or "devices"
    if act == "devices":
        items, raw = netdev.adb_devices()
        if ui.as_json:
            ui.emit_json({"adb": netdev.find_adb(), "devices": items, "raw": raw})
            return 0
        ui.write("adb: %s" % (netdev.find_adb() or "未找到"))
        ui.write(raw or "(空)")
        for d in items:
            ui.write("  %-22s %-12s %s" % (d["serial"], d["state"], d["model"]))
        return 0
    if act == "connect":
        if not args.addr:
            ui.err("用法: opsbox adb connect <ip:port>")
            return 1
        rc, out, addr = netdev.adb_connect(args.addr)
        ui.write(out or "(无输出)")
        return 0 if rc == 0 else 1
    if act == "disconnect":
        rc, out = netdev.adb_disconnect(args.addr or "")
        ui.write(out or "(无输出)")
        return 0
    if act == "scan":
        res = netdev.lan_adb_scan(args.cidr)
        ui.write("%s 扫 %d 台，5555 开放 %d 台：%s" % (
            res["cidr"], res["scanned"], len(res["found"]), ", ".join(res["found"]) or "无"))
        return 0
    if act == "mdns":
        rows, raw = netdev.adb_mdns_services()
        ui.write(raw or "(无输出)")
        return 0
    ui.err("未知动作: %s" % act)
    return 1


def cmd_com(args, ui):
    from . import netdev
    act = args.action or "list"
    if act == "list":
        rows = netdev.serial_ports()
        if ui.as_json:
            ui.emit_json({"ports": rows})
            return 0
        if not rows:
            ui.write("没有发现串口")
        for r in rows:
            ui.write("  %-6s %s" % (r["port"], r["friendly"] or ""))
        return 0
    if act == "send":
        if not args.port:
            ui.err('用法: opsbox com send COM3 "AT" [--baud 115200]')
            return 1
        text = args.text if args.text is not None else "AT\r\n"
        data = netdev.serial_echo(args.port, args.baud or 115200, text, wait=args.wait)
        ui.write("发送 %r → 收到 %d 字节：%s" % (text, len(data), data[:300]))
        return 0
    if act == "read":
        if not args.port:
            ui.err("用法: opsbox com read COM3 [--baud 115200] [--wait 1]")
            return 1
        sp = netdev.SerialPort(args.port, args.baud or 115200)
        sp.open()
        try:
            import time as _t
            _t.sleep(args.wait or 1.0)
            data = sp.read(8192)
        finally:
            sp.close()
        ui.write("收到 %d 字节：%s" % (len(data), data[:500]))
        return 0
    ui.err("未知动作: %s" % act)
    return 1


# ---------------------------------------------------------------- 集成工具（GitHub 高星）
def cmd_tools(args, ui):
    from . import integrations as IG
    if args.install:
        rc, out = IG.install_tool(args.install)
        ui.write(out or "")
        return 0 if rc == 0 else 1
    det = IG.detect()
    rows = []
    for t in IG.TOOLS:
        d = det.get(t["key"], {})
        rows.append({"name": t["name"], "stars": t["stars"], "installed": bool(d.get("found")),
                     "path": d.get("path", ""), "version": d.get("version", ""),
                     "repo": t["repo"], "desc": t["desc"]})
    if ui.as_json:
        ui.emit_json({"tools": rows})
        return 0
    ui.write("%-10s %-7s %-5s %s" % ("工具", "★", "状态", "版本 / 说明"))
    for r in rows:
        ui.write("  %-10s %-7s %-5s %s" % (r["name"], r["stars"], "已装" if r["installed"] else "未装",
                                            r["version"] or r["desc"]))
    ui.write("装一个：opsbox tools --install nmap")
    return 0


def cmd_pkg(args, ui):
    from . import integrations as IG
    act = (args.action or "list").lower()
    if act == "list":
        rows, rc, out = IG.winget_upgradable()
        if ui.as_json:
            ui.emit_json({"upgradable": rows})
            return 0
        for r in rows:
            ui.write("%-42s %-32s %-14s -> %s" % (r["name"][:42], r["id"], r["ver"], r["avail"]))
        ui.write("可升级 %d 个（opsbox pkg upgrade <id> / opsbox pkg upgrade --all）" % len(rows))
        return 0
    if act == "upgrade":
        if getattr(args, "all", False):
            rows, _rc, _out = IG.winget_upgradable()
            okay = 0
            for r in rows:
                rc, out = IG.winget_upgrade(r["id"])
                ui.write("[%s] %s" % ("OK" if rc == 0 else "FAIL", r["id"]))
                okay += 1 if rc == 0 else 0
            ui.write("完成 %d / %d" % (okay, len(rows)))
            return 0
        if not args.package:
            ui.err("用法: opsbox pkg upgrade <id> | opsbox pkg upgrade --all")
            return 1
        rc, out = IG.winget_upgrade(args.package)
        ui.write(out[-3000:])
        return 0 if rc == 0 else 1
    if act == "install":
        if not args.package:
            ui.err("用法: opsbox pkg install <id>")
            return 1
        rc, out = IG.winget_install(args.package)
        ui.write(out[-3000:])
        return 0 if rc == 0 else 1
    if act == "search":
        rows, rc, out = IG.winget_search(args.package or "")
        for r in rows[:40]:
            ui.write("%-42s %-36s %s" % (r["name"][:42], r["id"], r["ver"]))
        return 0
    ui.err("未知动作: %s" % act)
    return 1


def cmd_osq(args, ui):
    from . import integrations as IG
    if args.presets or (not args.sql and not args.preset):
        for i, (n, sql) in enumerate(IG.OSQ_PRESETS, 1):
            ui.write("%2d) %-22s %s" % (i, n, sql[:90]))
        ui.write('用法: opsbox osq "SELECT * FROM processes LIMIT 5" | opsbox osq --preset 1')
        return 0
    sql = args.sql and " ".join(args.sql) or ""
    if args.preset:
        sql = IG.OSQ_PRESETS[int(args.preset) - 1][1]
    rows, err = IG.osquery(sql)
    if err:
        ui.err("osquery 不可用: %s" % err)
        return 1
    if ui.as_json:
        ui.emit_json({"rows": rows})
        return 0
    if not rows:
        ui.write("(无结果)")
        return 0
    cols = list(rows[0].keys())
    ui.write(" | ".join(cols))
    for r in rows[:100]:
        ui.write(" | ".join(str(r.get(c, ""))[:40] for c in cols))
    ui.write("共 %d 行" % len(rows))
    return 0


def cmd_nmap(args, ui):
    from . import integrations as IG
    rows, err = IG.nmap_scan(args.target, ports=args.ports or "1-1024", timeout=args.timeout)
    if err:
        ui.err(err)
        return 1
    if ui.as_json:
        ui.emit_json({"rows": rows})
        return 0
    for r in rows:
        ui.write("%-16s %-6s %-8s %-14s %s" % (r["host"], r["port"], r["state"], r["service"], r["version"]))
    ui.write("共 %d 条" % len(rows))
    return 0


def cmd_iperf(args, ui):
    from . import integrations as IG
    res = IG.iperf3_test(args.host, port=args.port, seconds=args.secs, reverse=args.reverse)
    if ui.as_json:
        ui.emit_json(res)
        return 0 if res.get("ok") else 1
    if not res.get("ok"):
        ui.err(res.get("err", "失败"))
        return 1
    ui.write("%s %s:%d  ->  %.1f Mbps (%.1f MB/s)" % (
        res["direction"], res["host"], res["port"], res["mbps"], res["mbps"] / 8))
    return 0


# ---------------------------------------------------------------- 交换机（Cisco / H3C / 华为）
def cmd_sw(args, ui):
    from . import switchnet as SW
    if getattr(args, "name_opt", None) and not args.name:
        args.name = args.name_opt
    act = (args.action or "list").lower()
    devs = SW.load_devices()

    if act == "list":
        if ui.as_json:
            ui.emit_json({"devices": devs})
            return 0
        if not devs:
            ui.write("还没有交换机。添加：opsbox sw add --name core --host 192.168.1.2 --vendor cisco --user admin --password xxx")
            return 0
        for d in devs:
            ui.write("%-18s %-8s %-7s %s:%s  用户 %s" % (
                d.get("name"), d.get("vendor"), d.get("proto"),
                d.get("host"), d.get("port"), d.get("user") or "-"))
        return 0

    if act == "add":
        if not args.name or not args.host:
            ui.err("用法: opsbox sw add --name <名字> --host <IP> [--vendor cisco|h3c|huawei] [--proto telnet|ssh] "
                   "[--port 23] [--user admin] [--password xxx]")
            return 1
        proto = (args.proto or "telnet").lower()
        dev = {"name": args.name, "host": args.host, "proto": proto,
               "port": args.port or (22 if proto == "ssh" else 23),
               "vendor": (args.vendor or "cisco").lower(),
               "user": args.user or "", "password": args.password or "", "save_password": True}
        SW.upsert_device(dev)
        ui.write("已保存: %s (%s %s)" % (dev["name"], dev["vendor"], dev["host"]))
        return 0

    if act == "rm":
        if not args.name:
            ui.err("用法: opsbox sw rm <名字>")
            return 1
        SW.remove_device(args.name)
        ui.write("已删除 %s" % args.name)
        return 0

    # 下面都要连设备
    dev = next((d for d in devs if d.get("name") == args.name), None)
    if not dev:
        ui.err("没有设备 %r（opsbox sw list 看清单）" % args.name)
        return 1

    if act == "diff":
        files = SW.list_backups()
        if args.rest and len(args.rest) >= 2:
            d = SW.diff_files(args.rest[0], args.rest[1])
        else:
            mine = SW.list_backups(args.name)
            if len(mine) < 2:
                ui.err("备份不足 2 份，先备份：opsbox sw backup %s" % args.name)
                return 1
            d = SW.diff_files(mine[1], mine[0])
        ui.write(d or "(无差异)")
        return 0

    c = SW.SwitchClient(dev, timeout=10)
    try:
        c.connect()
    except Exception as exc:  # noqa: BLE001
        ui.err("连接失败: %s" % exc)
        return 1
    try:
        if act == "run":
            cmd = " ".join(args.rest).strip()
            if not cmd:
                ui.err('用法: opsbox sw run <名字> "show version"')
                return 1
            ui.write(c.run(cmd, idle=0.8, maxtime=120))
            return 0
        if act == "check":
            res = SW.health_check(c)
            for k, v in (res["summary"].get("info") or {}).items():
                ui.write("%-8s %s" % (k, v))
            for f in res["summary"].get("findings") or []:
                ui.write("  [%s] %s %s" % (f["level"], f["title"], f.get("detail", "")))
            if args.raw:
                for k, v in res["outputs"].items():
                    ui.write("\n### " + k)
                    ui.write(v[:3000])
            return 0
        if act == "backup":
            path, text = SW.backup_config(c)
            ui.write("已备份 %d 字节 → %s" % (len(text), path))
            return 0
        if act == "apply":
            cmds = [x for x in args.rest if x.strip()]
            if not cmds:
                ui.err('用法: opsbox sw apply <名字> "vlan 100" "name test" [--save]')
                return 1
            res = SW.apply_commands(c, cmds, save=bool(args.save))
            ui.write("下发 %d 条；改动 +%d / -%d 行" % (
                len(res["commands"]), res["stats"]["added"], res["stats"]["removed"]))
            ui.write("改前备份: %s" % res["before"])
            ui.write("改后备份: %s" % res["after"])
            ui.write(res["diff"][:4000] or "(无差异)")
            return 0
        ui.err("未知动作: %s" % act)
        return 1
    finally:
        c.close()


# ================================================================== 其它元命令
def cmd_lan(args, ui):
    from . import netinfo
    from .util import human_size
    cidr = args.cidr
    if not cidr:
        cidr, _ip = netinfo.local_subnet()
        if not cidr:
            ui.err("没找到活动网卡的网段，请手动指定，如 opsbox lan 192.168.1.0/24")
            return 1
    ui.write("扫描 %s …（ping 存活 → ARP → 端口指纹）" % cidr)
    res = netinfo.scan_lan(cidr)
    if ui.as_json:
        ui.emit_json(res)
        return 0
    rows = [[d["ip"] + (" ★" if d.get("is_gateway") else ""), d["hostname"] or "-", d["mac"] or "-",
             d["vendor"] or "-", d["kind"], ",".join(str(p) for p in d["ports"]) or "-"] for d in res["alive"]]
    ui.table(["IP", "主机名", "MAC", "厂商", "设备类型", "开放端口"], rows)
    ui.write("扫了 %d 个地址，发现 %d 台设备（★=网关）" % (res["scanned"], len(res["alive"])))
    return 0


def cmd_netdiag(args, ui):
    from . import netdiag
    res = netdiag.chain_diagnose()
    if ui.as_json:
        ui.emit_json(res)
        return 0
    for s in res["steps"]:
        mark = {"ok": "[OK]  ", "bad": "[FAIL]", "unknown": "[?]   "}.get(s["status"], s["status"])
        ui.write("%s %s - %s" % (mark, s["name"], s["detail"]))
    ui.write("")
    ui.write("结论: %s" % res["conclusion"])
    for a in res["advice"]:
        ui.write("  建议: %s" % a)
    return 0


def cmd_dnsbench(args, ui):
    from . import dnscheck
    rows = dnscheck.benchmark_dns(args.domain)
    if ui.as_json:
        ui.emit_json({"domain": args.domain, "results": rows})
        return 0
    table = [["#%d" % i, r["name"], r["server"], ("%s ms" % r["ms"]) if r["ok"] else (r["error"] or "无响应"),
              ",".join(r["answers"][:2]) if r["ok"] else ""] for i, r in enumerate(rows, 1)]
    ui.table(["排名", "DNS", "服务器", "延迟", "解析结果"], table, aligns=["right", "left", "left", "right", "left"])
    return 0


def cmd_fix(args, ui):
    from . import netdiag
    if args.key not in netdiag.FIX_BY_KEY:
        ui.err("可用修复项: %s" % ", ".join(netdiag.FIX_BY_KEY))
        return 1
    ok, out = netdiag.run_fix(args.key, args.iface)
    if ui.as_json:
        ui.emit_json({"key": args.key, "ok": ok, "output": out})
    else:
        ui.write(out)
        ui.ok("完成") if ok else ui.err("失败")
    return 0 if ok else 1


def cmd_hw(args, ui):
    from . import hardware
    info = hardware.collect()
    if ui.as_json:
        ui.emit_json(info)
    else:
        ui.write(hardware.summary_text(info))
    return 0


def cmd_trace(args, ui):
    from . import netinfo
    res = netinfo.traceroute(args.target, args.max_hops, args.timeout_ms)
    if ui.as_json:
        ui.emit_json(res)
        return 0
    ui.write("tracert %s：上级节点 %s · 上上级节点 %s" % (
        args.target, res.get("gateway") or "-", res.get("upstream") or "-"))
    for h in res.get("hops", []):
        ui.write("  %2d  %-16s %s" % (h["hop"], h["ip"] or "*", ("%s ms" % h["rtt_ms"]) if h.get("rtt_ms") is not None else ""))
    return 0


def cmd_bigfiles(args, ui):
    from . import cleanup
    min_bytes = int(float(args.min_mb) * 1024 * 1024)
    found = cleanup.find_large_files(args.path, min_bytes, limit=args.limit)
    for f in found:
        f["suggestion"] = cleanup.classify_bigfile(f["path"])
    if ui.as_json:
        ui.emit_json({"root": args.path, "count": len(found), "files": found})
        return 0
    rows = [[human_size(f["size"]), f["suggestion"], f["path"]] for f in found]
    ui.table(["大小", "清理建议", "路径"], rows, aligns=["right", "left", "left"])
    ui.write("共 %d 个 ≥ %s 的文件，合计 %s" % (
        len(found), human_size(min_bytes), human_size(sum(f["size"] for f in found))))
    return 0


def cmd_about(args, ui):
    if ui.as_json:
        ui.emit_json({"name": APP_NAME, "version": VERSION, "features": [
            "cmd/powershell/program 执行", "文件读写/检索/哈希", "端口扫描/主机发现/本地端口",
            "系统信息/进程/服务/磁盘/网络"]})
        return 0
    ui.write(BANNER)
    ui.write("")
    ui.write("能力分组：")
    ui.write("  exec    cmd / ps / run / shell / batch     执行与自动化")
    ui.write("  file    read write ls tree find grep hash tail copy move del mkdir   文件读写")
    ui.write("  scan    scan discover ping dns net ports du   扫描与网络")
    ui.write("  sys     sysinfo top proc kill svc disk env whoami   系统信息")
    ui.write("  ops     clean dnsdiag startup                C盘清理 / DNS排查 / 启动项")
    ui.write("  ai      ai (命令行) + GUI 内 AI 助手           接入本机 Hermes 配置的模型")
    ui.write("  gui     gui                                 图形界面（tkinter）")
    ui.write("")
    ui.write("所有子命令都支持 --json（机器可读）与 --out FILE（结果落盘），例如：")
    ui.write("  opsbox sysinfo --json --out report.json")
    return 0


def cmd_batch(args, ui):
    """按行读取命令文件，每行是一条 opsbox 子命令（不含 opsbox 前缀）。"""
    path = os.path.abspath(args.file)
    if not os.path.isfile(path):
        ui.err("批处理文件不存在: %s" % path)
        return 1
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        lines = fh.read().splitlines()

    parser = build_parser()
    failures = 0
    for idx, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ui.write("%s[%d] > %s%s" % (C.CYAN, idx, line, C.RESET) if C.enabled else "[%d] > %s" % (idx, line))
        try:
            tokens = shlex.split(line, posix=False)
        except ValueError as exc:
            ui.err("第 %d 行解析失败: %s" % (idx, exc))
            failures += 1
            continue
        tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in tokens]
        try:
            args2 = parser.parse_args(tokens)
            rc = execute(args2)
        except SystemExit as exc:
            rc = exc.code if isinstance(exc.code, int) else 1
        except Exception as exc:  # noqa: BLE001
            ui.err("第 %d 行执行出错: %s" % (idx, exc))
            rc = 1
        if rc:
            failures += 1
            if not args.keep_going:
                ui.warn("第 %d 行返回 %d，已中止（--keep-going 可继续）" % (idx, rc))
                break
    ui.write("批处理完成：%d 行，失败 %d" % (len([l for l in lines if l.strip() and not l.strip().startswith("#")]), failures))
    return 1 if failures else 0


def cmd_shell(args, ui):
    """交互式 opsbox 子命令解释器。"""
    parser = build_parser()
    ui.write(BANNER)
    ui.write("输入 help 查看命令，exit / quit 退出。回车执行 opsbox 子命令，例如：scan 127.0.0.1 -p 22,80,443")
    while True:
        try:
            line = input("opsbox> ").strip()
        except (EOFError, KeyboardInterrupt):
            ui.write("")
            break
        if not line:
            continue
        if line.lower() in ("exit", "quit", "q"):
            break
        if line.lower() in ("help", "?"):
            parser.print_help()
            continue
        if line.lower() in ("cls", "clear"):
            os.system("cls" if os.name == "nt" else "clear")
            continue
        try:
            tokens = shlex.split(line, posix=False)
        except ValueError as exc:
            ui.err("解析失败: %s" % exc)
            continue
        tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t for t in tokens]
        try:
            sub_args = parser.parse_args(tokens)
            execute(sub_args)
        except SystemExit:
            pass
        except Exception as exc:  # noqa: BLE001
            ui.err("执行出错: %s" % exc)
    return 0


# ================================================================== 参数解析
def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="以 JSON 格式输出（便于脚本二次处理）")
    common.add_argument("--out", metavar="FILE", default=argparse.SUPPRESS,
                        help="把输出结果同时保存到文件")
    common.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS, help="关闭彩色输出")
    common.add_argument("-q", "--quiet", action="store_true", default=argparse.SUPPRESS, help="安静模式（只保留错误）")

    p = argparse.ArgumentParser(
        prog="opsbox",
        description="opsbox - Windows 运维工具箱：命令执行(cmd/powershell) + 文件读写 + 端口/主机扫描 + 系统信息",
        epilog="示例: opsbox cmd \"ipconfig /all\" | opsbox ps \"Get-Service | ? Status -eq 'Running'\" | "
               "opsbox scan 192.168.1.1 -p 22,80,443 | opsbox read C:\\logs\\a.log --tail 50 | "
               "opsbox write out.txt -c \"hello\" --append",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("-V", "--version", action="version", version="opsbox %s" % VERSION)
    p.add_argument("--json", action="store_true", default=False, help="以 JSON 格式输出")
    p.add_argument("--out", metavar="FILE", default=None, help="把输出结果同时保存到文件")
    p.add_argument("--no-color", action="store_true", default=False, help="关闭彩色输出")
    p.add_argument("-q", "--quiet", action="store_true", default=False, help="安静模式（只保留错误）")

    sub = p.add_subparsers(dest="command_name", metavar="<命令>")

    def add(name, handler, help_text, alias=None, **kwargs):
        sp = sub.add_parser(name, help=help_text, description=help_text, parents=[common],
                            aliases=alias or [], **kwargs)
        sp.set_defaults(func=handler)
        return sp

    # ---------------- 执行类
    g = "1) 执行"
    sp = add("cmd", cmd_cmd, "%s：用 cmd.exe 执行命令" % g)
    sp.add_argument("command", nargs="+", help="要执行的 cmd 命令（建议整体加引号）")
    sp.add_argument("--timeout", type=float, default=0, help="超时秒数，0=不限")
    sp.add_argument("--cwd", default=None, help="工作目录")
    sp.add_argument("--stream", action="store_true", help="边执行边打印输出")

    sp = add("ps", cmd_ps, "%s：用 PowerShell 执行脚本" % g)
    sp.add_argument("command", nargs="+", help="PowerShell 脚本/命令")
    sp.add_argument("--pwsh", action="store_true", help="优先使用 PowerShell 7 (pwsh)")
    sp.add_argument("--timeout", type=float, default=0)
    sp.add_argument("--cwd", default=None)
    sp.add_argument("--stream", action="store_true")

    sp = add("run", cmd_run, "%s：直接启动程序（不经过 shell）" % g)
    sp.add_argument("program", nargs="+", help="可执行文件及参数，如: opsbox run ipconfig /all")
    sp.add_argument("--timeout", type=float, default=0)
    sp.add_argument("--cwd", default=None)
    sp.add_argument("--stream", action="store_true")

    add("shell", cmd_shell, "%s：交互式 opsbox 命令行" % g, alias=["repl"])
    sp = add("batch", cmd_batch, "%s：按文件批量执行 opsbox 子命令" % g)
    sp.add_argument("-f", "--file", required=True, help="每行一条 opsbox 子命令（# 开头为注释）")
    sp.add_argument("--keep-going", action="store_true", help="某行失败后继续执行")

    # ---------------- 文件读写
    g = "2) 文件"
    sp = add("read", fileops.cmd_read, "%s：读取文件（文本/十六进制，支持截取）" % g, alias=["cat"])
    sp.add_argument("path")
    sp.add_argument("--head", type=int, default=None, help="只看前 N 行")
    sp.add_argument("--tail", type=int, default=None, help="只看最后 N 行")
    sp.add_argument("--hex", action="store_true", help="十六进制显示")
    sp.add_argument("--text", action="store_true", help="强制按文本显示")
    sp.add_argument("--encoding", default=None, help="指定编码，如 gbk / utf-8")
    sp.add_argument("--max-bytes", default=None, help="最多读取的字节数，如 2M")
    sp.add_argument("--raw", action="store_true", help="不打印头部信息，只输出内容")

    sp = add("write", fileops.cmd_write, "%s：写文件（覆盖/追加，可建目录）" % g)
    sp.add_argument("path")
    sp.add_argument("-c", "--content", default=None, help="要写入的文本")
    sp.add_argument("--from-file", default=None, help="从另一个文件复制内容")
    sp.add_argument("--stdin", action="store_true", help="从标准输入读取内容")
    sp.add_argument("--append", action="store_true", help="追加而不是覆盖")
    sp.add_argument("--mkdir", action="store_true", help="自动创建父目录")
    sp.add_argument("--encoding", default="utf-8", help="文本编码（默认 utf-8）")
    sp.add_argument("--newline", action="store_true", default=True, help="自动补行尾换行（默认开）")
    sp.add_argument("--no-newline", dest="newline", action="store_false")
    sp.add_argument("--crlf", action="store_true", help="换行使用 \\r\\n")

    sp = add("ls", fileops.cmd_ls, "%s：列出目录" % g, alias=["dir"])
    sp.add_argument("path", nargs="?", default=".")
    sp.add_argument("-a", "--all", action="store_true", help="包含隐藏文件")
    sp.add_argument("--sort", choices=["name", "size", "time"], default="name")
    sp.add_argument("-r", "--reverse", action="store_true")

    sp = add("tree", fileops.cmd_tree, "%s：目录树" % g)
    sp.add_argument("path", nargs="?", default=".")
    sp.add_argument("--depth", type=int, default=2)

    sp = add("find", fileops.cmd_find, "%s：按名称/大小/时间查找文件" % g)
    sp.add_argument("path", nargs="?", default=".")
    sp.add_argument("--name", default="*", help="通配符，如 *.log")
    sp.add_argument("--type", choices=["f", "d"], default=None, help="f=只找文件, d=只找目录")
    sp.add_argument("--min-size", default=None, help="最小大小，如 10M")
    sp.add_argument("--max-size", default=None)
    sp.add_argument("--older-days", type=float, default=None, help="修改时间早于 N 天")
    sp.add_argument("--newer-days", type=float, default=None, help="修改时间在 N 天以内")
    sp.add_argument("--limit", type=int, default=200)

    sp = add("grep", fileops.cmd_grep, "%s：在文件内容里搜索正则" % g, alias=["findstr"])
    sp.add_argument("pattern")
    sp.add_argument("path", nargs="?", default=".")
    sp.add_argument("-i", "--ignore-case", action="store_true")
    sp.add_argument("--include", default="*", help="文件名通配符，如 *.log")
    sp.add_argument("--max", type=int, default=200, help="最多命中条数")
    sp.add_argument("--max-bytes", default=None)

    sp = add("hash", fileops.cmd_hash, "%s：计算文件哈希" % g)
    sp.add_argument("path")
    sp.add_argument("--algo", default="sha256", choices=["md5", "sha1", "sha256", "sha512"])
    sp.add_argument("--limit", type=int, default=200)

    sp = add("tail", fileops.cmd_tail, "%s：查看文件尾部，可 -f 实时跟踪" % g)
    sp.add_argument("path")
    sp.add_argument("-n", "--lines", type=int, default=20)
    sp.add_argument("-f", "--follow", action="store_true")
    sp.add_argument("--interval", type=float, default=0.5)

    sp = add("copy", fileops.cmd_copy, "%s：复制文件/目录" % g, alias=["cp"])
    sp.add_argument("src")
    sp.add_argument("dst")
    sp.add_argument("-r", "--recursive", action="store_true")

    sp = add("move", fileops.cmd_move, "%s：移动/重命名" % g, alias=["mv"])
    sp.add_argument("src")
    sp.add_argument("dst")

    sp = add("del", fileops.cmd_del, "%s：删除文件/目录" % g, alias=["rm", "rmdir"])
    sp.add_argument("path")
    sp.add_argument("-r", "--recursive", action="store_true")
    sp.add_argument("-f", "--force", action="store_true", help="不存在也不报错")
    sp.add_argument("--dry-run", action="store_true", help="只打印将要删除什么")

    sp = add("mkdir", fileops.cmd_mkdir, "%s：创建目录" % g)
    sp.add_argument("path")

    # ---------------- 扫描 / 网络
    g = "3) 扫描"
    sp = add("scan", scanners.cmd_scan, "%s：TCP 端口扫描（支持 CIDR 与端口段）" % g, alias=["portscan"])
    sp.add_argument("target", help="IP / 主机名 / CIDR，如 127.0.0.1 或 192.168.1.0/24")
    sp.add_argument("-p", "--ports", default="1-1024", help="端口，如 22,80,443 或 1-1024 或 http,https")
    sp.add_argument("--timeout", type=float, default=1.0, help="单个端口超时秒数")
    sp.add_argument("--threads", type=int, default=256)
    sp.add_argument("--banner", action="store_true", help="尝试抓取服务 Banner")
    sp.add_argument("--max-hosts", type=int, default=1024)

    sp = add("discover", scanners.cmd_discover, "%s：网段存活主机探测（ping 扫描）" % g)
    sp.add_argument("target", help="CIDR，如 192.168.1.0/24")
    sp.add_argument("--timeout-ms", type=int, default=400)
    sp.add_argument("--threads", type=int, default=128)
    sp.add_argument("--max-hosts", type=int, default=1024)

    sp = add("ping", scanners.cmd_ping, "%s：系统 ping" % g)
    sp.add_argument("host")
    sp.add_argument("-n", "--count", type=int, default=4)
    sp.add_argument("-w", "--timeout-ms", type=int, default=1000)

    sp = add("dns", scanners.cmd_dns, "%s：DNS 解析（含反向）" % g)
    sp.add_argument("name")
    sp.add_argument("--port", type=int, default=None)

    add("net", scanners.cmd_net, "%s：网卡 / IP / 流量" % g, alias=["ifconfig", "ipconfig"])
    sp = add("ports", scanners.cmd_ports, "%s：本机端口占用（端口 -> 进程）" % g, alias=["listen"])
    sp.add_argument("--listen", action="store_true", help="只看监听中的端口")
    sp.add_argument("--port", default=None, help="只看指定端口，如 443 或 8000-8100")
    sp.add_argument("--pid", type=int, default=None)

    sp = add("du", scanners.cmd_du, "%s：目录占用排行" % g)
    sp.add_argument("path", nargs="?", default=".")
    sp.add_argument("--top", type=int, default=20)

    # ---------------- 系统信息
    g = "4) 系统"
    add("sysinfo", sysinfo.cmd_sysinfo, "%s：系统概要（CPU/内存/磁盘/网络/启动时间）" % g, alias=["info"])
    sp = add("top", sysinfo.cmd_top, "%s：进程资源排行" % g)
    sp.add_argument("-n", type=int, default=15)
    sp.add_argument("--sort", choices=["cpu", "mem"], default="cpu")
    sp.add_argument("--interval", type=float, default=0.5)

    sp = add("proc", sysinfo.cmd_proc, "%s：进程列表/详情" % g, alias=["pslist"])
    sp.add_argument("--name", default=None, help="按名称过滤（子串）")
    sp.add_argument("--pid", type=int, default=None)
    sp.add_argument("--limit", type=int, default=50)

    sp = add("kill", sysinfo.cmd_kill, "%s：结束进程（PID 或映像名）" % g)
    sp.add_argument("target")
    sp.add_argument("-f", "--force", action="store_true", help="强杀")
    sp.add_argument("--dry-run", action="store_true")

    sp = add("svc", sysinfo.cmd_svc, "%s：Windows 服务列表" % g, alias=["service"])
    sp.add_argument("--name", default=None, help="按服务名/显示名过滤")
    sp.add_argument("--state", default=None, help="running / stopped")

    add("disk", sysinfo.cmd_disk, "%s：磁盘容量" % g, alias=["df"])
    sp = add("env", sysinfo.cmd_env, "%s：环境变量" % g)
    sp.add_argument("--filter", default=None)
    add("whoami", sysinfo.cmd_whoami, "%s：当前用户与权限" % g)

    # ---------------- 运维工具（v2 新增）
    g = "5) 运维"
    sp = add("clean", cmd_clean, "%s：C 盘清理扫描 / 清理" % g)
    sp.add_argument("--clean", action="store_true", help="执行清理（默认只扫描）")
    sp.add_argument("--all", action="store_true", help="包含默认未勾选的安全项 / 显示空分类")
    sp.add_argument("-y", "--yes", action="store_true", help="清理时不再询问")

    sp = add("dnsdiag", cmd_dnsdiag, "%s：DNS 排查（配置/hosts/耗时/公共 DNS 对比）" % g)
    sp.add_argument("domain")
    sp.add_argument("--no-public", action="store_true", help="不做公共 DNS 对比（更快）")

    sp = add("startup", cmd_startup, "%s：启动项管理（list/disable/enable/delete）" % g)
    sp.add_argument("action", nargs="?", default="list", choices=["list", "disable", "enable", "delete"])
    sp.add_argument("id", nargs="?", default=None)

    # ---------------- AI / GUI
    g = "6) AI / GUI"
    sp = add("ai", cmd_ai, "%s：向已配置的 AI 提问（不带问题则显示配置）" % g)
    sp.add_argument("prompt", nargs="*")
    sp.add_argument("--status", action="store_true")
    sp.add_argument("--model", default=None)
    sp.add_argument("--context", action="store_true", help="附带本机系统状态")

    sp = add("agent", cmd_agent,
             "%s：Agent 模式（pi agent 式工具循环：bash/read/write/edit + sysinfo/bigfiles/clean_scan/lan/dnsdiag/startup/ports）" % g,
             alias=["ag"])
    sp.add_argument("prompt", nargs="*", help="任务描述")
    sp.add_argument("--model", default=None)
    sp.add_argument("--max-steps", type=int, default=12)
    sp.add_argument("--context", action="store_true", help="附带本机系统状态")

    add("gui", cmd_gui, "%s：启动图形界面" % g, alias=["ui", "app"])

    add("hw", cmd_hw, "%s：设备详情（型号/系统版本/配置/硬盘健康）" % g, alias=["hwinfo", "device"])
    sp = add("trace", cmd_trace, "%s：tracert 前几跳：上级节点 / 上上级节点" % g)
    sp.add_argument("target", nargs="?", default="223.5.5.5")
    sp.add_argument("--max-hops", type=int, default=6)
    sp.add_argument("--timeout-ms", type=int, default=600)

    sp = add("bigfiles", cmd_bigfiles, "%s：扫描大盘的大文件并给出清理建议" % g, alias=["big"])
    sp.add_argument("path", nargs="?", default="C:\\")
    sp.add_argument("--min-mb", default="100", help="最小体积 MB，默认 100")
    sp.add_argument("--limit", type=int, default=50)

    sp = add("lan", cmd_lan, "%s：扫描同网段设备（ping + ARP + 端口指纹）" % g)
    sp.add_argument("cidr", nargs="?", default=None, help="网段，默认取本机活动网卡")

    add("netdiag", cmd_netdiag, "%s：分层网络诊断（网关→TCP443→DNS→HTTPS）" % g, alias=["diag"])

    sp = add("dnsbench", cmd_dnsbench, "%s：公共 DNS 测速排行" % g)
    sp.add_argument("domain", nargs="?", default="www.baidu.com")

    sp = add("fix", cmd_fix, "%s：执行网络修复动作（需管理员会弹 UAC）" % g)
    sp.add_argument("key", help="flushdns / winsock_reset / tcp_reset / dns_ali / dns_dhcp ...")
    sp.add_argument("--iface", default=None, help="网卡名（默认自动取活动网卡）")

    # ---------------- 外设 / 调试
    g = "7) 外设 / 调试"
    add("usb", cmd_usb, "%s：列出 USB 外设（VID:PID / 状态 / 实例 ID）" % g, alias=["usbdev"])

    add("bt", cmd_bt, "%s：蓝牙服务与设备列表" % g, alias=["bluetooth"])

    sp = add("adb", cmd_adb, "%s：无线 ADB（devices / connect / disconnect / scan / mdns）" % g, alias=["android"])
    sp.add_argument("action", nargs="?", default="devices",
                    choices=["devices", "connect", "disconnect", "scan", "mdns"])
    sp.add_argument("addr", nargs="?", default=None, help="ip:port")
    sp.add_argument("--cidr", default=None, help="scan 用的网段，默认本机网段")

    sp = add("com", cmd_com, "%s：串口调试（list / send / read）" % g, alias=["serial"])
    sp.add_argument("action", nargs="?", default="list", choices=["list", "send", "read"])
    sp.add_argument("port", nargs="?", default=None, help="COM3")
    sp.add_argument("text", nargs="?", default=None, help="要发送的文本，默认 AT\\r\\n")
    sp.add_argument("--baud", type=int, default=115200)
    sp.add_argument("--wait", type=float, default=0.6)

    # ---------------- 集成工具（GitHub 高星开源项目）
    g = "8) 集成工具（GitHub 高星）"
    sp = add("tools", cmd_tools, "%s：外接工具清单/状态（--install <key> 用 winget 装）" % g, alias=["integrations"])
    sp.add_argument("--install", default=None, help="nmap / osquery / iperf3 / glances / fastfetch ...")

    sp = add("pkg", cmd_pkg, "%s：winget 软件包管理（list / upgrade --all / install <id> / search <词>）" % g)
    sp.add_argument("action", nargs="?", default="list", choices=["list", "upgrade", "install", "search"])
    sp.add_argument("package", nargs="?", default=None)
    sp.add_argument("--all", action="store_true", help="upgrade 时升级全部")

    sp = add("osq", cmd_osq, "%s：osquery SQL 查主机（--presets 看预设）" % g, alias=["osquery"])
    sp.add_argument("sql", nargs="*")
    sp.add_argument("--preset", type=int, default=None, help="1..10 预设编号")
    sp.add_argument("--presets", action="store_true")

    sp = add("nmap", cmd_nmap, "%s：nmap -sV 服务/版本识别" % g)
    sp.add_argument("target")
    sp.add_argument("--ports", default="1-1024")
    sp.add_argument("--timeout", type=float, default=300)

    sp = add("iperf", cmd_iperf, "%s：iperf3 吞吐测速" % g)
    sp.add_argument("host")
    sp.add_argument("--port", type=int, default=5201)
    sp.add_argument("--secs", type=int, default=5)
    sp.add_argument("--reverse", action="store_true", help="反向上传测速")

    # ---------------- 交换机配置助手
    g = "9) 交换机（Cisco / H3C / 华为）"
    sp = add("sw", cmd_sw, "%s：交换机助手（list/add/rm/run/check/backup/apply/diff）" % g, alias=["switch"])
    sp.add_argument("action", nargs="?", default="list",
                    choices=["list", "add", "rm", "run", "check", "backup", "apply", "diff"])
    sp.add_argument("name", nargs="?", default=None, help="设备名（add 时用 --name）")
    sp.add_argument("rest", nargs="*", help="run: 命令；apply: 一行一条配置；diff: 两个备份文件")
    sp.add_argument("--name", dest="name_opt", default=None)
    sp.add_argument("--host", default=None)
    sp.add_argument("--vendor", default="cisco", help="cisco / h3c / huawei")
    sp.add_argument("--proto", default="telnet", help="telnet / ssh")
    sp.add_argument("--port", type=int, default=0)
    sp.add_argument("--user", default=None)
    sp.add_argument("--password", default=None)
    sp.add_argument("--save", action="store_true", help="apply 后顺手保存配置")
    sp.add_argument("--raw", action="store_true", help="check 时把原始输出也打出来")

    add("about", cmd_about, "关于本工具")

    return p


# ================================================================== 分发
def execute(args):
    handler = getattr(args, "func", None)
    if handler is None:
        return 0
    as_json = bool(getattr(args, "json", False))
    no_color = bool(getattr(args, "no_color", False))
    init_color(enable_ansi() and not no_color and not as_json)
    ui = UI(as_json=as_json, quiet=bool(getattr(args, "quiet", False)), color=(C.enabled))
    try:
        rc = handler(args, ui) or 0
    except KeyboardInterrupt:
        ui.write("")
        ui.err("已中断")
        rc = 130
    except BrokenPipeError:
        rc = 0
    except Exception as exc:  # noqa: BLE001
        ui.err("执行出错: %s: %s" % (type(exc).__name__, exc))
        if os.environ.get("OPSBOX_DEBUG"):
            traceback.print_exc()
        rc = 1
    try:
        ui.flush_out(getattr(args, "out", None))
    except Exception:
        pass
    return rc


def main(argv=None):
    setup_stdio()
    parser = build_parser()
    argv = list(sys.argv[1:]) if argv is None else list(argv)
    if not argv:
        print(BANNER)
        parser.print_help()
        return 0
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # --help / --version / 参数错误
        code = exc.code
        return code if isinstance(code, int) else 0
    return execute(args)
