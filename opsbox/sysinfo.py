# -*- coding: utf-8 -*-
"""opsbox · 系统信息类命令：sysinfo / top / proc / kill / svc / disk / env / whoami"""
from __future__ import annotations

import ctypes
import os
import platform
import socket
import subprocess
import time

from .util import C, decode_bytes, fmt_time, human_seconds, human_size

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

try:  # psutil 可选：没有就退回系统命令
    import psutil
except Exception:  # pragma: no cover
    psutil = None


# ------------------------------------------------------------------ sysinfo
def collect_sysinfo():
    data = {
        "hostname": socket.gethostname(),
        "os": platform.platform(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }
    if psutil is None:
        try:
            usage = __import__("shutil").disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
            data["disk_total"] = usage.total
            data["disk_used"] = usage.used
            data["disk_free"] = usage.free
        except Exception:
            pass
        return data

    data["cpu_count"] = psutil.cpu_count(logical=True)
    data["cpu_physical"] = psutil.cpu_count(logical=False) or "-"
    data["cpu_percent"] = psutil.cpu_percent(interval=0.3)
    try:
        freq = psutil.cpu_freq()
        data["cpu_freq_mhz"] = round(freq.current, 0) if freq else None
    except Exception:
        data["cpu_freq_mhz"] = None

    vm = psutil.virtual_memory()
    data["mem_total"] = vm.total
    data["mem_used"] = vm.total - vm.available
    data["mem_percent"] = vm.percent
    try:
        sm = psutil.swap_memory()
        data["swap_total"] = sm.total
        data["swap_percent"] = sm.percent
    except Exception:
        pass

    boot = psutil.boot_time()
    data["boot_time"] = fmt_time(boot)
    data["uptime"] = human_seconds(time.time() - boot)

    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except Exception:
            continue
        disks.append({"device": part.device, "mountpoint": part.mountpoint, "fstype": part.fstype,
                      "total": usage.total, "used": usage.used, "free": usage.free, "percent": usage.percent})
    data["disks"] = disks

    try:
        users = [{"name": u.name, "host": u.host, "terminal": u.terminal} for u in psutil.users()]
        data["users"] = users
    except Exception:
        data["users"] = []

    try:
        io = psutil.net_io_counters()
        data["net_sent"] = io.bytes_sent
        data["net_recv"] = io.bytes_recv
    except Exception:
        pass
    return data


def cmd_sysinfo(args, ui):
    data = collect_sysinfo()

    if ui.as_json:
        ui.emit_json(data)
        return 0

    ui.title("系统概要")
    ui.write("  主机名      : %s" % data.get("hostname"))
    ui.write("  操作系统    : %s" % data.get("os"))
    ui.write("  架构        : %s" % data.get("arch"))
    ui.write("  CPU         : %s 逻辑核 / %s 物理核%s  当前占用 %s%%" % (
        data.get("cpu_count"), data.get("cpu_physical", "-"),
        " @ %.0fMHz" % data["cpu_freq_mhz"] if data.get("cpu_freq_mhz") else "",
        data.get("cpu_percent", "-")))
    if "mem_total" in data:
        ui.write("  内存        : 已用 %s / 共 %s (%.1f%%)" % (
            human_size(data["mem_used"]), human_size(data["mem_total"]), data.get("mem_percent", 0)))
    if "swap_total" in data:
        ui.write("  虚拟内存    : 已用 %.1f%% / 共 %s" % (data.get("swap_percent", 0), human_size(data["swap_total"])))
    ui.write("  启动时间    : %s（已运行 %s）" % (data.get("boot_time", "-"), data.get("uptime", "-")))

    if data.get("disks"):
        ui.blank()
        ui.title("磁盘")
        rows = [[d["mountpoint"], d["fstype"] or "-", human_size(d["total"]), human_size(d["used"]),
                 human_size(d["free"]), "%.0f%%" % d["percent"]] for d in data["disks"]]
        ui.table(["挂载点", "文件系统", "总容量", "已用", "可用", "占比"], rows,
                 aligns=["left", "left", "right", "right", "right", "right"])
    if data.get("users"):
        ui.blank()
        ui.title("登录会话")
        for u in data["users"]:
            ui.write("  %s @ %s (%s)" % (u["name"], u["host"] or "-", u["terminal"] or "-"))
    if "net_sent" in data:
        ui.blank()
        ui.write("  网络累计    : 发送 %s / 接收 %s" % (human_size(data["net_sent"]), human_size(data["net_recv"])))
    return 0


# ------------------------------------------------------------------ top
def _tasklist_fallback():
    rows = []
    try:
        proc = subprocess.run(["tasklist", "/fo", "csv", "/nh"], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW, timeout=20)
        for line in decode_bytes(proc.stdout).splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 5:
                rows.append({"pid": int(parts[1]) if parts[1].isdigit() else 0, "name": parts[0],
                             "mem_rss": int(parts[4].replace(",", "").replace(" K", "").replace("K", "").strip() or 0) * 1024,
                             "cpu_percent": None})
    except Exception:
        pass
    return rows


def cmd_top(args, ui):
    n = args.n or 15
    rows = []
    if psutil is not None:
        procs = []
        for p in psutil.process_iter(["pid", "name", "username"]):
            procs.append(p)
        for p in procs:  # 第一次调用建立基线
            try:
                p.cpu_percent(None)
            except Exception:
                pass
        time.sleep(max(0.3, args.interval or 0.5))
        for p in procs:
            try:
                info = p.info
                if (info.get("name") or "") == "System Idle Process":
                    continue  # Windows 空闲进程的 CPU% 会 >100%，没有参考意义
                mem = p.memory_info().rss
                rows.append({"pid": info["pid"], "name": info["name"] or "?",
                             "user": info.get("username") or "",
                             "cpu_percent": round(p.cpu_percent(None), 1),
                             "mem_rss": mem,
                             "mem_percent": round(p.memory_percent(), 2)})
            except Exception:
                continue
    else:
        rows = _tasklist_fallback()

    if args.sort == "mem":
        rows.sort(key=lambda r: r.get("mem_rss", 0), reverse=True)
    else:
        rows.sort(key=lambda r: (r.get("cpu_percent") or 0, r.get("mem_rss", 0)), reverse=True)
    rows = rows[:n]

    if ui.as_json:
        ui.emit_json({"count": len(rows), "sort": args.sort, "processes": rows})
        return 0

    table = [[r["pid"], r["name"], "%.1f" % (r.get("cpu_percent") or 0), human_size(r.get("mem_rss", 0)),
              "%.1f" % (r.get("mem_percent") or 0), (r.get("user") or "")[:28]] for r in rows]
    ui.table(["PID", "进程名", "CPU%", "内存", "内存%", "用户"], table,
             aligns=["right", "left", "right", "right", "right", "left"])
    ui.write("按 %s 排序，显示前 %d 个进程" % ("内存" if args.sort == "mem" else "CPU", len(rows)))
    return 0


# ------------------------------------------------------------------ proc
def cmd_proc(args, ui):
    if psutil is None:
        ui.err("proc 命令依赖 psutil")
        return 1
    rows = []
    for p in psutil.process_iter(["pid", "ppid", "name", "username", "status", "create_time"]):
        info = p.info
        if args.name and args.name.lower() not in (info.get("name") or "").lower():
            continue
        if args.pid and info.get("pid") != args.pid:
            continue
        try:
            exe = p.exe()
        except Exception:
            exe = ""
        try:
            cmdline = " ".join(p.cmdline())
        except Exception:
            cmdline = ""
        rows.append({"pid": info["pid"], "ppid": info.get("ppid"), "name": info.get("name"),
                     "user": info.get("username"), "status": info.get("status"),
                     "exe": exe, "cmdline": cmdline, "create_time": fmt_time(info.get("create_time") or 0)})
    rows.sort(key=lambda r: r["pid"])
    if ui.as_json:
        ui.emit_json({"count": len(rows), "processes": rows})
        return 0
    limit = args.limit or 50
    table = [[r["pid"], r["ppid"], r["name"], r["status"], r["create_time"],
              (r["exe"] or r["cmdline"] or "")[:60]] for r in rows[:limit]]
    ui.table(["PID", "PPID", "名称", "状态", "启动时间", "可执行文件/命令行"], table,
             aligns=["right", "right", "left", "left", "left", "left"])
    ui.write("共 %d 个进程（显示 %d）" % (len(rows), min(limit, len(rows))))
    return 0


# ------------------------------------------------------------------ kill
def cmd_kill(args, ui):
    target = str(args.target)
    pids = []
    if target.isdigit():
        pids = [int(target)]
    elif psutil is not None:
        for p in psutil.process_iter(["pid", "name"]):
            if (p.info.get("name") or "").lower() == target.lower():
                pids.append(p.info["pid"])
        if not pids:
            for p in psutil.process_iter(["pid", "name"]):
                if target.lower() in (p.info.get("name") or "").lower():
                    pids.append(p.info["pid"])
    if not pids:
        ui.err("没有找到匹配的进程: %s" % target)
        return 1
    if args.dry_run:
        ui.write("[dry-run] 将结束以下 PID: %s" % ", ".join(str(p) for p in pids))
        return 0

    done, failed = [], []
    for pid in pids:
        ok = False
        if psutil is not None:
            try:
                proc = psutil.Process(pid)
                proc.kill() if args.force else proc.terminate()
                ok = True
            except Exception:
                ok = False
        if not ok:
            cmd = ["taskkill", "/PID", str(pid), "/T"] + (["/F"] if args.force else [])
            try:
                res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=CREATE_NO_WINDOW)
                ok = res.returncode == 0
            except Exception:
                ok = False
        (done if ok else failed).append(pid)

    if ui.as_json:
        ui.emit_json({"killed": done, "failed": failed, "force": bool(args.force)})
    else:
        if done:
            ui.ok("已结束 PID: %s" % ", ".join(map(str, done)))
        if failed:
            ui.warn("结束失败（可能权限不足）: %s" % ", ".join(map(str, failed)))
    return 0 if done else 1


# ------------------------------------------------------------------ svc
def _services():
    rows = []
    if psutil is not None:
        try:
            for svc in psutil.win_service_iter():
                try:
                    info = svc.as_dict()
                except Exception:
                    continue
                rows.append({"name": info.get("name"), "display_name": info.get("display_name"),
                             "status": info.get("status"), "start_type": info.get("start_type"),
                             "pid": info.get("pid")})
        except Exception:
            pass
    if rows:
        return rows

    # 兜底：sc query
    try:
        res = subprocess.run(["sc", "query", "state=", "all"], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW, timeout=30)
        cur = None
        for line in decode_bytes(res.stdout).splitlines():
            line = line.strip()
            if line.startswith("SERVICE_NAME:"):
                cur = {"name": line.split(":", 1)[1].strip(), "display_name": "", "status": "", "start_type": "", "pid": None}
                rows.append(cur)
            elif cur is not None and line.startswith("STATE"):
                cur["status"] = line.split(":", 1)[1].strip()
            elif cur is not None and line.startswith("WIN32_EXIT_CODE"):
                pass
    except Exception:
        pass
    return rows


def cmd_svc(args, ui):
    rows = _services()
    if args.name:
        kw = args.name.lower()
        rows = [r for r in rows if kw in (r.get("name") or "").lower() or kw in (r.get("display_name") or "").lower()]
    if args.state:
        rows = [r for r in rows if args.state.lower() in str(r.get("status") or "").lower()]
    rows.sort(key=lambda r: (str(r.get("status")), str(r.get("name"))))

    if ui.as_json:
        ui.emit_json({"count": len(rows), "services": rows})
        return 0
    table = [[r.get("name"), (r.get("display_name") or "")[:40], r.get("status"), r.get("start_type"), r.get("pid") or ""]
             for r in rows]
    ui.table(["服务名", "显示名", "状态", "启动类型", "PID"], table)
    ui.write("共 %d 个服务（--state running 可过滤）" % len(rows))
    return 0


# ------------------------------------------------------------------ disk / env / whoami
def cmd_disk(args, ui):
    if psutil is not None:
        parts = psutil.disk_partitions(all=False)
        rows = []
        for p in parts:
            try:
                u = psutil.disk_usage(p.mountpoint)
            except Exception:
                continue
            rows.append({"mount": p.mountpoint, "fstype": p.fstype, "total": u.total, "used": u.used,
                         "free": u.free, "percent": u.percent})
    else:
        import shutil
        u = shutil.disk_usage(args.path or os.environ.get("SystemDrive", "C:") + "\\")
        rows = [{"mount": args.path or "C:\\", "fstype": "", "total": u.total, "used": u.used,
                 "free": u.free, "percent": round(u.used * 100.0 / u.total, 1) if u.total else 0}]
    if ui.as_json:
        ui.emit_json({"disks": rows})
        return 0
    table = [[r["mount"], r["fstype"], human_size(r["total"]), human_size(r["used"]),
              human_size(r["free"]), "%.1f%%" % r["percent"]] for r in rows]
    ui.table(["挂载点", "文件系统", "总容量", "已用", "可用", "占比"], table,
             aligns=["left", "left", "right", "right", "right", "right"])
    return 0


def cmd_env(args, ui):
    items = sorted(os.environ.items())
    if args.filter:
        items = [(k, v) for k, v in items if args.filter.lower() in k.lower() or args.filter.lower() in v.lower()]
    if ui.as_json:
        ui.emit_json({"count": len(items), "env": dict(items)})
        return 0
    for k, v in items:
        ui.write("%s=%s" % (k, v))
    ui.write("共 %d 个环境变量" % len(items))
    return 0


def cmd_whoami(args, ui):
    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        is_admin = (os.geteuid() == 0) if hasattr(os, "geteuid") else False
    info = {
        "user": os.environ.get("USERNAME") or os.environ.get("USER") or "?",
        "domain": os.environ.get("USERDOMAIN") or socket.gethostname(),
        "computer": socket.gethostname(),
        "is_admin": is_admin,
        "cwd": os.getcwd(),
        "pid": os.getpid(),
    }
    if ui.as_json:
        ui.emit_json(info)
        return 0
    ui.write("用户      : %s\\%s" % (info["domain"], info["user"]))
    ui.write("计算机    : %s" % info["computer"])
    ui.write("管理员权限: %s" % ("是" if is_admin else "否（部分操作会受限）"))
    ui.write("当前目录  : %s" % info["cwd"])
    ui.write("进程 PID  : %s" % info["pid"])
    return 0
