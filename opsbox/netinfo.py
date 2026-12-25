# -*- coding: utf-8 -*-
"""opsbox · 网络信息：网卡 / IP / 网关 / DNS 配置、路由跳点(tracert)、短 ping / 长 ping"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading

from .shellrun import run_process, run_ps
from .util import decode_bytes

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_PS_NET = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$out = @{}
$out.adapters = @(Get-NetIPConfiguration | ForEach-Object {
  [pscustomobject]@{
    Name = $_.InterfaceAlias
    Desc = $_.InterfaceDescription
    IPv4 = @($_.IPv4Address | ForEach-Object { $_.IPAddress + '/' + $_.PrefixLength }) -join ','
    GW   = @($_.IPv4DefaultGateway | ForEach-Object { $_.NextHop }) -join ','
    DNS  = @($_.DNSServer | ForEach-Object { $_.ServerAddresses }) -join ','
  }
})
$out.routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object InterfaceAlias,NextHop,RouteMetric)
$out | ConvertTo-Json -Depth 5 -Compress
"""


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _split(value):
    return [p.strip() for p in (value or "").split(",") if p.strip()]


# ---------------------------------------------------------------- 网卡 / IP / 网关 / DNS
def snapshot():
    """返回 {adapters:[{name,desc,ipv4[],gateway[],dns[],active}], gateways:[...]}"""
    rc, out, _ = run_ps(_PS_NET, timeout=60)
    data = None
    if out:
        start, end = out.find("{"), out.rfind("}")
        if start >= 0 and end > start:
            try:
                data = json.loads(out[start:end + 1])
            except ValueError:
                data = None
    data = data or {}

    adapters = []
    for a in _as_list(data.get("adapters")):
        if not isinstance(a, dict):
            continue
        ipv4 = _split(a.get("IPv4"))
        gateway = _split(a.get("GW"))
        dns = [d for d in _split(a.get("DNS")) if not d.lower().startswith("fec0:")]
        adapters.append({
            "name": a.get("Name") or "",
            "desc": a.get("Desc") or "",
            "ipv4": ipv4,
            "gateway": gateway,
            "dns": dns,
            "active": bool(ipv4 and gateway),
        })

    gateways = []
    for r in _as_list(data.get("routes")):
        if isinstance(r, dict) and r.get("NextHop"):
            gateways.append({"iface": r.get("InterfaceAlias"), "nexthop": r.get("NextHop"),
                             "metric": r.get("RouteMetric")})
    gateways.sort(key=lambda g: g.get("metric") or 0)
    return {"adapters": adapters, "gateways": gateways}


def primary_gateway(snap=None):
    snap = snap or snapshot()
    if snap.get("gateways"):
        return snap["gateways"][0]["nexthop"]
    for a in snap.get("adapters", []):
        if a["gateway"]:
            return a["gateway"][0]
    return ""


# ---------------------------------------------------------------- 跳点（上级 / 上上级节点）
def traceroute(target="223.5.5.5", max_hops=6, timeout_ms=600):
    """用系统 tracert 解析前几跳：hop1=上级节点(网关)，hop2=上上级节点"""
    if os.name == "nt":
        args = ["tracert", "-d", "-h", str(max_hops), "-w", str(timeout_ms), target]
    else:
        args = ["traceroute", "-n", "-m", str(max_hops), "-w", "1", target]
    rc, out, elapsed = run_process(args, timeout=max_hops * (timeout_ms / 1000.0) + 20)
    hops = []
    for line in out.splitlines():
        m = re.match(r"^\s*(\d+)\s+(.*)$", line)
        if not m:
            continue
        idx = int(m.group(1))
        rest = m.group(2)
        ips = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", rest)
        if not ips:
            hops.append({"hop": idx, "ip": "", "rtt_ms": None, "timeout": True})
            continue
        rtt = None
        rm = re.search(r"(\d+)\s*ms", rest)
        if rm:
            rtt = int(rm.group(1))
        hops.append({"hop": idx, "ip": ips[-1], "rtt_ms": rtt, "timeout": False})

    result = {"target": target, "hops": hops, "elapsed": elapsed, "raw": out}
    result["gateway"] = next((h["ip"] for h in hops if h["hop"] == 1 and h["ip"]), "")
    result["upstream"] = next((h["ip"] for h in hops if h["hop"] == 2 and h["ip"]), "")
    return result


# ---------------------------------------------------------------- ping
def _parse_summary(text):
    stats = {"sent": None, "recv": None, "lost": None, "loss_pct": None,
             "min": None, "max": None, "avg": None}
    patterns = [
        (r"(?:已发送|Sent)\s*=\s*(\d+)", "sent"),
        (r"(?:已接收|Received)\s*=\s*(\d+)", "recv"),
        (r"(?:丢失|Lost)\s*=\s*(\d+)", "lost"),
    ]
    for pat, key in patterns:
        m = re.search(pat, text)
        if m:
            stats[key] = int(m.group(1))
    m = re.search(r"\((\d+)%\s*(?:丢失|loss)\)", text)
    if m:
        stats["loss_pct"] = int(m.group(1))
    m = re.search(r"(?:最短|Minimum)\s*=\s*(\d+)\s*ms", text)
    if m:
        stats["min"] = int(m.group(1))
    m = re.search(r"(?:最长|Maximum)\s*=\s*(\d+)\s*ms", text)
    if m:
        stats["max"] = int(m.group(1))
    m = re.search(r"(?:平均|Average)\s*=\s*(\d+)\s*ms", text)
    if m:
        stats["avg"] = int(m.group(1))
    return stats


def ping_short(host, count=4, timeout_ms=1000):
    """短 ping：执行 N 次并返回原文 + 统计"""
    if os.name == "nt":
        args = ["ping", "-n", str(count), "-w", str(timeout_ms), host]
    else:
        args = ["ping", "-c", str(count), "-W", "1", host]
    rc, out, elapsed = run_process(args, timeout=count * (timeout_ms / 1000.0) + 20)
    stats = _parse_summary(out)
    stats.update({"output": out, "returncode": rc, "elapsed": elapsed, "host": host, "count": count})
    return stats


class LongPing:
    """长 ping：`ping -t` 持续执行，逐行回调 + 累计统计，可随时 stop()"""

    def __init__(self):
        self.proc = None
        self.running = False
        self.stats = {}

    def start(self, host, on_line, on_stats=None):
        if self.running:
            return False
        self.stats = {"host": host, "sent": 0, "recv": 0, "lost": 0,
                      "min": None, "max": None, "sum": 0.0}
        if os.name == "nt":
            args = ["ping", "-t", host]
        else:
            args = ["ping", host]
        try:
            self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            on_line("[无法启动 ping] %s" % exc)
            return False
        self.running = True
        threading.Thread(target=self._reader, args=(on_line, on_stats), daemon=True).start()
        return True

    def _reader(self, on_line, on_stats):
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                line = decode_bytes(raw).strip()
                if not line:
                    continue
                if re.search(r"(来自|Reply from|请求超时|Request timed out|无法访问|unreachable)", line):
                    st = self.stats
                    st["sent"] += 1
                    m = re.search(r"(?:时间|time)[=<]\s*(\d+)\s*ms", line)
                    if m:
                        rtt = int(m.group(1))
                        st["recv"] += 1
                        st["sum"] += rtt
                        st["min"] = rtt if st["min"] is None else min(st["min"], rtt)
                        st["max"] = rtt if st["max"] is None else max(st["max"], rtt)
                    else:
                        st["lost"] += 1
                    if on_stats:
                        on_stats(dict(st))
                on_line(line)
        finally:
            self.running = False

    def stop(self):
        proc, self.proc = self.proc, None
        self.running = False
        if proc and proc.poll() is None:
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=CREATE_NO_WINDOW)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def stats_line(st):
    """把统计字典拼成一行文字"""
    sent = st.get("sent") or 0
    recv = st.get("recv") or 0
    lost = st.get("lost") or 0
    loss = (lost * 100.0 / sent) if sent else 0.0
    avg = (st.get("sum", 0) / recv) if recv and st.get("sum") is not None else None
    parts = ["已发送 %d" % sent, "已接收 %d" % recv, "丢失 %d (%.1f%%)" % (lost, loss)]
    if st.get("min") is not None:
        parts.append("最短 %d ms" % st["min"])
    if avg is not None:
        parts.append("平均 %.0f ms" % avg)
    if st.get("max") is not None:
        parts.append("最长 %d ms" % st["max"])
    return " · ".join(parts)


# ---------------------------------------------------------------- 局域网设备扫描
# 常见厂商 OUI 前缀（够用就好）
_OUI = {
    "00:1A:2B": "Ayecom", "00:50:56": "VMware", "00:0C:29": "VMware", "00:05:69": "VMware",
    "00:1C:42": "Parallels", "52:54:00": "QEMU/KVM", "08:00:27": "VirtualBox",
    "00:1B:21": "Intel", "3C:F0:11": "Intel", "8C:16:45": "Intel", "F4:8C:50": "Intel",
    "D8:BB:C1": "Huawei", "48:8B:0A": "Huawei", "00:E0:FC": "Huawei", "24:69:68": "Huawei",
    "F0:B4:29": "Xiaomi", "64:CC:2E": "Xiaomi", "8C:BE:BE": "Xiaomi", "50:8F:4C": "Xiaomi",
    "D4:6E:0E": "TP-Link", "50:64:2B": "TP-Link", "EC:17:2F": "TP-Link", "B0:4E:26": "TP-Link",
    "00:0D:3A": "Microsoft", "00:15:5D": "Microsoft Hyper-V", "7C:1E:52": "Microsoft",
    "00:26:B9": "Dell", "B8:2A:72": "Dell", "F8:B1:56": "Dell",
    "3C:D9:2B": "HP", "94:57:A5": "HP", "00:1F:29": "HP",
    "54:E1:AD": "Lenovo", "8C:16:45:0": "Lenovo", "00:12:5A": "Lenovo",
    "00:1B:44": "SanDisk", "28:CD:C1": "Samsung", "5C:0A:5B": "Samsung",
    "AC:DE:48": "Apple", "F0:18:98": "Apple", "A4:83:E7": "Apple", "F4:5C:89": "Apple",
    "3C:22:FB": "Apple", "9C:FC:01": "Apple", "DC:A6:32": "Raspberry Pi", "B8:27:EB": "Raspberry Pi",
    "00:1A:79": "Hikvision", "C0:56:E3": "Hikvision", "3C:EF:8C": "Dahua", "90:02:A9": "Dahua",
    "24:0A:C4": "Espressif", "30:AE:A4": "Espressif", "A4:CF:12": "Espressif", "AC:67:B2": "Espressif",
    "00:17:88": "Philips Hue", "EC:FA:BC": "Tuya", "68:57:2D": "Tuya", "D8:1F:12": "Tuya",
    "00:1E:C0": "Micro-Star", "1C:69:7A": "Elitegroup", "70:85:C2": "ASUS", "04:D4:C4": "ASUS",
    "50:EB:F6": "ASUS", "00:11:32": "Synology", "00:08:9B": "ICP", "00:25:90": "Super Micro",
    "44:38:39": "Cumulus", "00:1C:14": "VMware", "00:09:0F": "Fortinet", "F4:8E:92": "Xiaomi",
    "28:6C:07": "Xiaomi", "78:11:DC": "Xiaomi", "0C:1D:AF": "Xiaomi", "64:09:80": "Xiaomi",
    "8C:53:C3": "Xiaomi", "34:CE:00": "Xiaomi", "10:2A:B3": "Xiaomi", "14:F6:5A": "Xiaomi",
}

# 用这些端口大致判断设备类型
_FINGERPRINT_PORTS = [80, 443, 445, 139, 22, 3389, 8080, 8000, 53, 9100, 554, 62078, 5000]


def _norm_mac(mac: str) -> str:
    mac = (mac or "").replace("-", ":").upper()
    return mac


def vendor_of(mac: str) -> str:
    mac = _norm_mac(mac)
    if not mac or mac == "00:00:00:00:00:00":
        return ""
    prefix = mac[:8]
    if prefix in _OUI:
        return _OUI[prefix]
    prefix2 = mac[:5] + ":0"   # 兼容少数 3 字节不齐的表项
    return _OUI.get(prefix2, "")


def arp_table() -> dict:
    """解析 arp -a → {ip: mac}"""
    table = {}
    try:
        rc, out, _ = run_process(["arp", "-a"], timeout=15)
    except Exception:
        return table
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and re.match(r"^\d+\.\d+\.\d+\.\d+$", parts[0]):
            mac = parts[1].replace("-", ":").upper()
            if re.match(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", mac):
                table[parts[0]] = mac
    return table


def local_subnet(snap=None):
    """返回 (cidr, ip) —— 取当前活动网卡的 IPv4 网段，如 ('192.168.1.0/24', '192.168.1.23')"""
    import ipaddress as _ip
    snap = snap or snapshot()
    for a in snap.get("adapters", []):
        if not a.get("active"):
            continue
        for cidr in a.get("ipv4", []):
            try:
                iface = _ip.ip_interface(cidr)
            except ValueError:
                continue
            if iface.version != 4 or iface.ip.is_loopback or iface.ip.is_link_local:
                continue
            net = iface.network
            if net.num_addresses > 4096:      # /20 以上太大，收敛到 /24
                net = _ip.ip_network("%s/24" % iface.ip, strict=False)
            return str(net), str(iface.ip)
    return "", ""


def _fingerprint(ip, ports, timeout=0.35):
    """快速探测常见端口，返回开放端口列表"""
    open_ports = []
    for p in ports:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            if s.connect_ex((ip, p)) == 0:
                open_ports.append(p)
        except OSError:
            pass
        finally:
            s.close()
    return open_ports


def guess_kind(ip, ports, gateway=""):
    if gateway and ip == gateway:
        return "网关 / 路由器"
    p = set(ports)
    if 9100 in p:
        return "打印机"
    if 554 in p:
        return "摄像头 / NVR"
    if 3389 in p:
        return "Windows (RDP)"
    if 445 in p or 139 in p:
        return "Windows 主机"
    if 22 in p:
        return "Linux / 网络设备"
    if 62078 in p:
        return "iPhone"
    if 53 in p and (80 in p or 443 in p):
        return "路由器 / DNS"
    if 80 in p or 443 in p or 8080 in p or 8000 in p:
        return "Web 设备"
    return "未知设备"


def scan_lan(cidr, timeout_ms=600, threads=128, fingerprint=True, progress=None):
    """扫描同网段设备：ping 存活 → ARP 拿 MAC → 反查主机名 → 端口指纹判断类型"""
    import ipaddress as _ip
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from .scanners import ping_once

    net = _ip.ip_network(cidr, strict=False)
    hosts = [str(h) for h in net.hosts()]
    if len(hosts) > 1024:
        raise ValueError("网段太大（%d 台），请用 /22 以内的范围" % len(hosts))

    alive, done = [], {"n": 0}

    def probe(h):
        ok = ping_once(h, timeout_ms)
        done["n"] += 1
        if progress and done["n"] % 16 == 0:
            try:
                progress(done["n"], len(hosts))
            except Exception:
                pass
        return h, ok

    with ThreadPoolExecutor(max_workers=threads) as pool:
        for h, ok in pool.map(probe, hosts):
            if ok:
                alive.append(h)

    arp = arp_table()
    gw = primary_gateway()
    results = []

    def enrich(ip):
        mac = arp.get(ip, "")
        name = ""
        try:
            name = socket.gethostbyaddr(ip)[0]
        except Exception:
            name = ""
        ports = _fingerprint(ip, _FINGERPRINT_PORTS) if fingerprint else []
        return {"ip": ip, "mac": mac, "vendor": vendor_of(mac) if mac else "",
                "hostname": name, "ports": ports,
                "kind": guess_kind(ip, ports, gw), "alive": True,
                "is_gateway": ip == gw}

    with ThreadPoolExecutor(max_workers=64) as pool:
        results = list(pool.map(enrich, alive))

    results.sort(key=lambda r: tuple(int(x) for x in r["ip"].split(".")))
    return {"cidr": cidr, "scanned": len(hosts), "alive": results,
            "gateway": gw, "local_ip": ""}
