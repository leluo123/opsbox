# -*- coding: utf-8 -*-
"""opsbox · 扫描类命令：端口扫描(scan) / 主机发现(discover) / ping / dns / 网卡(net) / 本地端口(ports) / 目录占用(du)"""
from __future__ import annotations

import ipaddress
import os
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .util import C, decode_bytes, human_size

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

SERVICE_MAP = {
    21: "ftp", 22: "ssh", 23: "telnet", 25: "smtp", 53: "dns", 67: "dhcp", 69: "tftp",
    80: "http", 88: "kerberos", 110: "pop3", 111: "rpcbind", 123: "ntp", 135: "msrpc",
    137: "netbios", 139: "netbios-ssn", 143: "imap", 161: "snmp", 389: "ldap", 443: "https",
    445: "smb", 465: "smtps", 514: "syslog", 587: "submission", 636: "ldaps", 873: "rsync",
    993: "imaps", 995: "pop3s", 1080: "socks", 1433: "mssql", 1521: "oracle", 1723: "pptp",
    2049: "nfs", 2181: "zookeeper", 2375: "docker", 2376: "docker-tls", 3306: "mysql",
    3389: "rdp", 5432: "postgres", 5672: "amqp", 5900: "vnc", 5985: "winrm", 5986: "winrm-tls",
    6379: "redis", 6443: "kube-api", 7001: "weblogic", 8080: "http-alt", 8081: "http-alt",
    8443: "https-alt", 8888: "http-alt", 9000: "php-fpm", 9090: "prometheus", 9200: "elasticsearch",
    11211: "memcached", 27017: "mongodb",
}
NAME_TO_PORT = {v: k for k, v in SERVICE_MAP.items()}


# ------------------------------------------------------------------ 端口/主机解析
def parse_ports(spec: str):
    """'22,80,443' / '1-1024' / 'ssh,http,8000-8010' -> [int, ...]"""
    ports = set()
    for part in str(spec).replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
            if start > end:
                start, end = end, start
            ports.update(range(max(1, start), min(65535, end) + 1))
        elif part.isdigit():
            ports.add(int(part))
        elif part.lower() in NAME_TO_PORT:
            ports.add(NAME_TO_PORT[part.lower()])
        else:
            raise ValueError("无法识别的端口: %s" % part)
    return sorted(p for p in ports if 0 < p < 65536)


def expand_targets(target: str, max_hosts: int = 1024):
    """支持单 IP、主机名、CIDR（如 192.168.1.0/24）"""
    if "/" in target:
        net = ipaddress.ip_network(target, strict=False)
        hosts = [str(h) for h in net.hosts()]
        if len(hosts) > max_hosts:
            raise ValueError("目标范围太大（%d 个地址），上限 %d；可改用更小的网段" % (len(hosts), max_hosts))
        return hosts
    return [target]


def _resolve(host: str):
    """返回可连接的 IPv4 地址；解析失败返回 None"""
    try:
        return socket.gethostbyname(host)
    except OSError:
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET)
            return infos[0][4][0] if infos else None
        except OSError:
            return None


def _scan_one(ip: str, port: int, timeout: float, grab: bool):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        if sock.connect_ex((ip, port)) == 0:
            banner = ""
            if grab:
                try:
                    sock.settimeout(0.5)
                    data = sock.recv(256)
                    banner = decode_bytes(data).strip().replace("\r", " ").replace("\n", " ")
                    banner = banner[:120]
                except OSError:
                    banner = ""
            return port, banner
    except OSError:
        return None
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return None


# ------------------------------------------------------------------ scan
def scan_hosts(target, ports_spec="1-1024", timeout=1.0, threads=256, banner=False, max_hosts=1024):
    """扫描核心（CLI 与 GUI 共用）。返回 {target,hosts,ports_scanned,attempts,open[],elapsed}"""
    ports = parse_ports(ports_spec)
    hosts = expand_targets(target, max_hosts)
    resolved = {}
    for h in hosts:
        ip = _resolve(h)
        if ip:
            resolved[h] = ip
    if not resolved:
        raise ValueError("无法解析目标: %s" % target)

    total = len(resolved) * len(ports)
    if total > 2_000_000:
        raise ValueError("扫描量过大（%d 次连接），请缩小端口范围" % total)

    started = time.time()
    open_results = []
    futures = {}
    with ThreadPoolExecutor(max_workers=threads or 256) as pool:
        for host, ip in resolved.items():
            for port in ports:
                fut = pool.submit(_scan_one, ip, port, timeout, banner)
                futures[fut] = (host, port)
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                port, banner_text = res
                host, _ = futures[fut]
                open_results.append({"host": host, "port": port,
                                     "service": SERVICE_MAP.get(port, ""), "banner": banner_text})
    open_results.sort(key=lambda r: (r["host"], r["port"]))
    return {"target": target, "hosts": resolved, "ports_scanned": len(ports), "attempts": total,
            "open": open_results, "elapsed": time.time() - started}


def cmd_scan(args, ui):
    try:
        res = scan_hosts(args.target, args.ports or "1-1024", timeout=args.timeout,
                         threads=args.threads, banner=args.banner, max_hosts=args.max_hosts)
    except ValueError as exc:
        ui.err(str(exc))
        return 1

    open_results = res["open"]
    elapsed = res["elapsed"]
    payload = {"target": res["target"], "hosts": res["hosts"], "ports_scanned": res["ports_scanned"],
               "attempts": res["attempts"], "open_count": len(open_results),
               "elapsed_sec": round(elapsed, 2), "results": open_results}
    if ui.as_json:
        ui.emit_json(payload)
        return 0

    ui.write("%s目标 %s（%d 主机）· 端口 %d 个 · 共 %d 次探测 · 用时 %.1fs%s" % (
        C.BOLD, args.target, len(res["hosts"]), res["ports_scanned"], res["attempts"], elapsed, C.RESET))
    if not open_results:
        ui.write("没有发现开放的端口")
        return 0
    rows = [[r["host"], r["port"], r["service"] or "-", r["banner"] or "-"] for r in open_results]
    ui.table(["主机", "端口", "服务(推断)", "Banner"], rows, aligns=["left", "right", "left", "left"])
    ui.write("%s开放 %d 个端口%s" % (C.GREEN, len(open_results), C.RESET))
    return 0


# ------------------------------------------------------------------ ping / discover
def ping_once(host: str, timeout_ms: int = 500) -> bool:
    if os.name == "nt":
        cmd = ["ping", "-n", "1", "-w", str(timeout_ms), host]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, timeout_ms // 1000)), host]
    try:
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=CREATE_NO_WINDOW, timeout=timeout_ms / 1000.0 + 3)
        return res.returncode == 0
    except Exception:
        return False


def cmd_ping(args, ui):
    count = args.count or 4
    if os.name == "nt":
        cmd = ["ping", "-n", str(count), "-w", str(args.timeout_ms or 1000), args.host]
    else:
        cmd = ["ping", "-c", str(count), args.host]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=CREATE_NO_WINDOW, timeout=count * 2 + 10)
        out = decode_bytes(proc.stdout)
    except subprocess.TimeoutExpired:
        ui.err("ping 超时")
        return 1
    except FileNotFoundError:
        ui.err("系统没有 ping 命令")
        return 1
    if ui.as_json:
        ui.emit_json({"host": args.host, "count": count, "returncode": proc.returncode, "output": out.strip()})
    else:
        ui.write(out.rstrip())
    return 0 if proc.returncode == 0 else 1


def cmd_discover(args, ui):
    try:
        hosts = expand_targets(args.target, args.max_hosts or 1024)
    except ValueError as exc:
        ui.err(str(exc))
        return 1
    started = time.time()
    threads = args.threads or 128
    alive = []
    with ThreadPoolExecutor(max_workers=threads) as pool:
        futures = {pool.submit(ping_once, h, args.timeout_ms or 400): h for h in hosts}
        for fut in as_completed(futures):
            if fut.result():
                alive.append(futures[fut])
    alive.sort(key=lambda x: tuple(int(p) for p in x.split(".")) if x.replace(".", "").isdigit() else (x,))
    elapsed = time.time() - started
    if ui.as_json:
        ui.emit_json({"target": args.target, "scanned": len(hosts), "alive_count": len(alive),
                      "alive": alive, "elapsed_sec": round(elapsed, 2)})
        return 0
    ui.write("扫描 %d 个地址，存活 %d 台，用时 %.1fs" % (len(hosts), len(alive), elapsed))
    for h in alive:
        ui.write("  %s%s%s" % (C.GREEN, h, C.RESET))
    return 0


# ------------------------------------------------------------------ dns
def cmd_dns(args, ui):
    name = args.name
    try:
        infos = socket.getaddrinfo(name, args.port or None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        ui.err("解析失败: %s" % exc)
        return 1
    seen = []
    for info in infos:
        addr = info[4][0]
        if addr not in seen:
            seen.append(addr)
    reverse = {}
    for addr in seen:
        try:
            reverse[addr] = socket.gethostbyaddr(addr)[0]
        except Exception:
            reverse[addr] = ""
    payload = {"name": name, "addresses": seen, "reverse": reverse}
    if ui.as_json:
        ui.emit_json(payload)
        return 0
    ui.write("解析 %s ->" % name)
    for addr in seen:
        ui.write("  %-40s %s" % (addr, reverse.get(addr, "")))
    return 0


# ------------------------------------------------------------------ 网卡
def cmd_net(args, ui):
    adapters = []
    try:
        import psutil
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
        io = psutil.net_io_counters(pernic=True)
        for nic, lst in addrs.items():
            item = {"name": nic, "addresses": [], "isup": bool(stats.get(nic).isup) if nic in stats else None,
                    "speed_mbps": getattr(stats.get(nic), "speed", None),
                    "mac": "", "bytes_sent": io.get(nic).bytes_sent if nic in io else 0,
                    "bytes_recv": io.get(nic).bytes_recv if nic in io else 0}
            for a in lst:
                if a.family == socket.AF_INET:
                    item["addresses"].append("%s/%s" % (a.address, a.netmask))
                elif a.family == socket.AF_INET6:
                    item["addresses"].append("%s (v6)" % a.address.split("%")[0])
                elif str(a.family).startswith("AddressFamily.AF_LINK") or getattr(a, "family", None) == psutil.AF_LINK:
                    item["mac"] = a.address
            adapters.append(item)
    except Exception as exc:  # psutil 缺失/权限问题 -> 退回 ipconfig
        try:
            proc = subprocess.run(["ipconfig", "/all"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  creationflags=CREATE_NO_WINDOW, timeout=20)
            out = decode_bytes(proc.stdout)
        except Exception:
            ui.err("获取网卡信息失败: %s" % exc)
            return 1
        if ui.as_json:
            ui.emit_json({"adapters": [], "raw": out})
        else:
            ui.write(out.rstrip())
        return 0

    if ui.as_json:
        ui.emit_json({"adapters": adapters})
        return 0
    for item in adapters:
        flag = "UP" if item["isup"] else "DOWN"
        color = C.GREEN if item["isup"] else C.GRAY
        speed = ("%sMbps" % item["speed_mbps"]) if item.get("speed_mbps") else ""
        ui.write("%s[%s] %s%s  %s  %s" % (color, flag, item["name"], C.RESET, item["mac"], speed))
        for addr in item["addresses"]:
            ui.write("      %s" % addr)
        ui.write("      上行 %s / 下行 %s" % (human_size(item["bytes_sent"]), human_size(item["bytes_recv"])))
    return 0


# ------------------------------------------------------------------ 本地端口占用
def _local_connections():
    """返回 [(proto, local_ip, local_port, remote, status, pid, proc_name)]"""
    rows = []
    try:
        import psutil
        names = {}
        for conn in psutil.net_connections(kind="inet"):
            pid = conn.pid
            if pid and pid not in names:
                try:
                    names[pid] = psutil.Process(pid).name()
                except Exception:
                    names[pid] = "?"
            laddr = conn.laddr
            raddr = conn.raddr
            rows.append({
                "proto": "TCP" if conn.type == socket.SOCK_STREAM else "UDP",
                "local_ip": getattr(laddr, "ip", "") if laddr else "",
                "local_port": getattr(laddr, "port", 0) if laddr else 0,
                "remote": ("%s:%s" % (raddr.ip, raddr.port)) if raddr else "-",
                "status": conn.status or "-",
                "pid": pid or 0,
                "process": names.get(pid, "-"),
            })
        return rows
    except Exception:
        pass

    # 兜底：解析 netstat -ano
    try:
        proc = subprocess.run(["netstat", "-ano"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=CREATE_NO_WINDOW, timeout=20)
        for line in decode_bytes(proc.stdout).splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[0].upper() in ("TCP", "UDP"):
                proto = parts[0].upper()
                local = parts[1]
                remote = parts[2] if proto == "TCP" else "-"
                status = parts[3] if proto == "TCP" else "-"
                pid = parts[-1]
                ip, _, port = local.rpartition(":")
                rows.append({"proto": proto, "local_ip": ip.strip("[]"), "local_port": int(port) if port.isdigit() else 0,
                             "remote": remote, "status": status, "pid": int(pid) if pid.isdigit() else 0,
                             "process": "-"})
    except Exception:
        pass
    return rows


def cmd_ports(args, ui):
    rows = _local_connections()
    if args.listen:
        rows = [r for r in rows if r["status"].upper().startswith("LISTEN") or r["proto"] == "UDP"]
    if args.port:
        want = set(parse_ports(str(args.port)))
        rows = [r for r in rows if r["local_port"] in want]
    if args.pid:
        rows = [r for r in rows if r["pid"] == args.pid]
    rows.sort(key=lambda r: (r["local_port"], r["local_ip"]))

    if ui.as_json:
        ui.emit_json({"count": len(rows), "connections": rows})
        return 0
    table = [[r["proto"], r["local_ip"], r["local_port"], r["status"], r["pid"], r["process"], r["remote"]] for r in rows]
    ui.table(["协议", "本地IP", "端口", "状态", "PID", "进程", "远端"], table,
             aligns=["left", "left", "right", "left", "right", "left", "left"])
    ui.write("共 %d 条连接记录（--listen 只看监听）" % len(rows))
    return 0


# ------------------------------------------------------------------ 目录占用
def dir_size(path: str) -> int:
    total = 0
    for cur, _dirs, files in os.walk(path, onerror=lambda e: None):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(cur, name))
            except OSError:
                pass
    return total


def cmd_du(args, ui):
    root = os.path.abspath(args.path or ".")
    if not os.path.isdir(root):
        ui.err("目录不存在: %s" % root)
        return 1
    items = []
    file_total = 0
    try:
        entries = list(os.scandir(root))
    except OSError as exc:
        ui.err("读取失败: %s" % exc)
        return 1
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                items.append({"name": entry.name, "type": "dir", "size": dir_size(entry.path)})
            else:
                size = entry.stat(follow_symlinks=False).st_size
                file_total += size
                items.append({"name": entry.name, "type": "file", "size": size})
        except OSError:
            continue
    items.sort(key=lambda x: x["size"], reverse=True)
    total = sum(i["size"] for i in items)
    top = items[: args.top or 20]
    if ui.as_json:
        ui.emit_json({"path": root, "total": total, "items": top})
        return 0
    ui.write("%s 合计 %s（%d 项）" % (root, human_size(total), len(items)))
    rows = [[human_size(i["size"]), "%.1f%%" % (i["size"] * 100.0 / total if total else 0),
             "DIR" if i["type"] == "dir" else "FILE", i["name"]] for i in top]
    ui.table(["大小", "占比", "类型", "名称"], rows, aligns=["right", "right", "left", "left"])
    return 0
