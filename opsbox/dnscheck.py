# -*- coding: utf-8 -*-
"""opsbox · DNS 排查：系统 DNS 配置 / hosts / 解析耗时 / 多 DNS 对比 / 结论建议

自带一个极简 DNS 客户端（UDP 53 + RFC1035 报文解析），不依赖 nslookup，输出也不受系统语言影响。
"""
from __future__ import annotations

import ctypes
import os
import random
import re
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

QTYPES = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "PTR": 12, "MX": 15, "TXT": 16, "AAAA": 28}
QTYPE_NAMES = {v: k for k, v in QTYPES.items()}
PUBLIC_DNS = ["223.5.5.5", "119.29.29.29", "114.114.114.114", "8.8.8.8"]
HOSTS_PATH = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "drivers", "etc", "hosts")


# ---------------------------------------------------------------- 系统 DNS 配置
class _IP_ADDR_STRING(ctypes.Structure):
    pass


_IP_ADDR_STRING._fields_ = [
    ("Next", ctypes.POINTER(_IP_ADDR_STRING)),
    ("IpAddress", ctypes.c_char * 16),
    ("IpMask", ctypes.c_char * 16),
    ("Context", ctypes.c_ulong),
]


class _FIXED_INFO(ctypes.Structure):
    _fields_ = [
        ("HostName", ctypes.c_char * 132),
        ("DomainName", ctypes.c_char * 132),
        ("CurrentDnsServer", ctypes.c_void_p),
        ("DnsServerList", _IP_ADDR_STRING),
        ("NodeType", ctypes.c_uint),
        ("ScopeId", ctypes.c_char * 260),
        ("EnableRouting", ctypes.c_uint),
        ("EnableProxy", ctypes.c_uint),
        ("EnableDns", ctypes.c_uint),
    ]


def get_dns_servers():
    """返回系统配置的 DNS 服务器列表（iphlpapi.GetNetworkParams，语言无关）。"""
    servers = []
    try:
        buf = ctypes.create_string_buffer(8192)
        size = ctypes.c_ulong(8192)
        ret = ctypes.windll.iphlpapi.GetNetworkParams(buf, ctypes.byref(size))
        if ret == 0:
            info = ctypes.cast(buf, ctypes.POINTER(_FIXED_INFO)).contents
            node = info.DnsServerList
            for _ in range(16):
                ip = node.IpAddress.decode("ascii", "ignore")
                if ip and ip not in servers:
                    servers.append(ip)
                if not node.Next:
                    break
                node = node.Next.contents
    except Exception:
        pass

    if not servers:  # 兜底：解析 ipconfig /all
        try:
            out = subprocess.run(["ipconfig", "/all"], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW,
                                 timeout=20).stdout.decode("gbk", "ignore")
            for line in out.splitlines():
                if "DNS" in line.upper():
                    for ip in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", line):
                        if ip not in servers:
                            servers.append(ip)
        except Exception:
            pass
    return servers


# ---------------------------------------------------------------- hosts
def read_hosts():
    entries = []
    try:
        with open(HOSTS_PATH, "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    for host in parts[1:]:
                        entries.append((parts[0], host.lower()))
    except OSError:
        pass
    return entries


def hosts_hits(domain):
    domain = domain.lower().rstrip(".")
    hits = []
    for ip, host in read_hosts():
        if host == domain or host == "*." + domain or domain.endswith("." + host.lstrip("*.")):
            hits.append({"ip": ip, "host": host})
    return hits


# ---------------------------------------------------------------- 极简 DNS 客户端
def _encode_name(name: str) -> bytes:
    out = b""
    for label in [p for p in name.strip(".").split(".") if p]:
        raw = label.encode("idna") if any(ord(c) > 127 for c in label) else label.encode("ascii")
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def _read_name(data: bytes, offset: int):
    labels = []
    jumped = False
    end = offset
    hops = 0
    while offset < len(data) and hops < 64:
        hops += 1
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            ptr = ((length & 0x3F) << 8) | data[offset + 1]
            if not jumped:
                end = offset + 2
            offset = ptr
            jumped = True
            continue
        labels.append(data[offset + 1: offset + 1 + length].decode("utf-8", "replace"))
        offset += 1 + length
    return ".".join(labels), (end if jumped else offset)


def dns_query(name, qtype="A", server="223.5.5.5", timeout=3.0):
    """发一个 DNS 查询。返回 {ok, server, qtype, elapsed_ms, rcode, answers[], error}"""
    result = {"ok": False, "server": server, "qtype": qtype.upper(), "elapsed_ms": None,
              "rcode": None, "answers": [], "error": None}
    qt = QTYPES.get(qtype.upper(), 1)
    tid = random.randrange(0, 65536)
    packet = struct.pack("!HHHHHH", tid, 0x0100, 1, 0, 0, 0) + _encode_name(name) + struct.pack("!HH", qt, 1)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    started = time.time()
    try:
        sock.sendto(packet, (server, 53))
        data, _ = sock.recvfrom(4096)
    except socket.timeout:
        result["error"] = "超时（%ss 内无应答）" % timeout
        result["elapsed_ms"] = round((time.time() - started) * 1000)
        return result
    except OSError as exc:
        result["error"] = str(exc)
        return result
    finally:
        sock.close()

    result["elapsed_ms"] = round((time.time() - started) * 1000)
    if len(data) < 12:
        result["error"] = "响应过短"
        return result

    _tid, flags, qdcount, ancount, _ns, _ar = struct.unpack("!HHHHHH", data[:12])
    result["rcode"] = flags & 0xF
    offset = 12
    for _ in range(qdcount):  # 跳过 question 段
        _n, offset = _read_name(data, offset)
        offset += 4

    answers = []
    for _ in range(ancount):
        _n, offset = _read_name(data, offset)
        if offset + 10 > len(data):
            break
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[offset:offset + 10])
        offset += 10
        rd_start = offset
        rdata = data[offset: offset + rdlen]
        offset += rdlen
        tname = QTYPE_NAMES.get(rtype, str(rtype))
        if rtype == 1 and rdlen == 4:
            answers.append({"type": "A", "value": socket.inet_ntoa(rdata)})
        elif rtype == 28 and rdlen == 16:
            answers.append({"type": "AAAA", "value": socket.inet_ntop(socket.AF_INET6, rdata)})
        elif rtype in (2, 5, 12):
            val, _ = _read_name(data, rd_start)
            answers.append({"type": tname, "value": val})
        elif rtype == 15:
            pref = struct.unpack("!H", data[rd_start:rd_start + 2])[0]
            val, _ = _read_name(data, rd_start + 2)
            answers.append({"type": "MX", "value": "%d %s" % (pref, val)})
        elif rtype == 16:
            txt = rdata[1:1 + rdata[0]].decode("utf-8", "replace") if rdata else ""
            answers.append({"type": "TXT", "value": txt})
    result["answers"] = answers
    result["ok"] = True
    return result


# ---------------------------------------------------------------- 系统解析 & ping
def resolve_system(name):
    started = time.time()
    try:
        infos = socket.getaddrinfo(name, None)
        addrs = []
        for info in infos:
            addr = info[4][0]
            if addr not in addrs:
                addrs.append(addr)
        return {"ok": True, "addresses": addrs, "elapsed_ms": round((time.time() - started) * 1000), "error": None}
    except socket.gaierror as exc:
        return {"ok": False, "addresses": [], "elapsed_ms": round((time.time() - started) * 1000),
                "error": "getaddrinfo 失败: %s" % exc}


def ping_ip(host, timeout_ms=800):
    """返回 (ok, rtt_ms)"""
    cmd = (["ping", "-n", "1", "-w", str(timeout_ms), host] if os.name == "nt"
           else ["ping", "-c", "1", "-W", "1", host])
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=CREATE_NO_WINDOW, timeout=timeout_ms / 1000.0 + 4)
        text = proc.stdout.decode("gbk", "ignore")
        ok = proc.returncode == 0
        m = re.search(r"[=<]\s*(\d+)\s*ms", text)
        return ok, (int(m.group(1)) if m else None)
    except Exception:
        return False, None


def flush_dns():
    try:
        proc = subprocess.run(["ipconfig", "/flushdns"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=CREATE_NO_WINDOW, timeout=20)
        return proc.returncode == 0, proc.stdout.decode("gbk", "ignore").strip()
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------- 综合诊断
def diagnose(domain, timeout=3.0, with_public=True):
    domain = (domain or "").strip().lower().rstrip(".")
    report = {"domain": domain, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "checks": []}
    checks = report["checks"]

    def add(level, title, detail=""):
        checks.append({"level": level, "title": title, "detail": detail})

    if not domain:
        add("fail", "域名为空", "请输入要排查的域名")
        return report

    servers = get_dns_servers()
    report["system_dns"] = servers
    if servers:
        add("ok", "系统 DNS 配置", ", ".join(servers))
    else:
        add("warn", "未检测到 DNS 服务器配置", "可能是 DHCP 未下发或网络未连接")

    # 1. 系统解析
    sysres = resolve_system(domain)
    report["system_resolve"] = sysres
    if sysres["ok"]:
        add("ok", "系统解析成功", "%s（%d ms）" % (", ".join(sysres["addresses"][:6]), sysres["elapsed_ms"]))
        if sysres["elapsed_ms"] > 1500:
            add("warn", "解析偏慢", "系统解析耗时 %d ms，>1500ms 建议换成更近的 DNS" % sysres["elapsed_ms"])
    else:
        add("fail", "系统解析失败", sysres["error"] or "")

    # 2. hosts
    hits = hosts_hits(domain)
    report["hosts"] = hits
    if hits:
        add("warn", "hosts 文件存在覆盖记录", "; ".join("%s -> %s" % (h["ip"], h["host"]) for h in hits[:5]))
    else:
        add("ok", "hosts 文件无覆盖", "未被本地 hosts 劫持/改写")

    # 3. 直接用每个系统 DNS 查询
    queries = []
    for s in servers[:4]:
        queries.append(dns_query(domain, "A", s, timeout))
    report["system_dns_queries"] = queries
    for q in queries:
        if q["ok"] and q["rcode"] == 0:
            vals = [a["value"] for a in q["answers"] if a["type"] in ("A", "CNAME")]
            add("ok", "DNS %s 应答正常" % q["server"], "%s（%s ms）" % (", ".join(vals) or "无记录", q["elapsed_ms"]))
        elif q["ok"]:
            add("warn", "DNS %s 返回 rcode=%s" % (q["server"], q["rcode"]), "非 0 表示域名不存在或被拒")
        else:
            add("fail", "DNS %s 无响应" % q["server"], q["error"] or "")

    # 4. 公共 DNS 对比
    if with_public:
        with ThreadPoolExecutor(max_workers=len(PUBLIC_DNS)) as pool:
            pubs = list(pool.map(lambda s: dns_query(domain, "A", s, timeout), PUBLIC_DNS))
        report["public_dns"] = pubs
        base = set(a for a in (sysres.get("addresses") or []) if ":" not in a)
        for p in pubs:
            vals = set(a["value"] for a in p["answers"] if a["type"] == "A")
            if p["ok"] and vals:
                same = "一致" if (not base or vals == base) else "不一致"
                add("ok" if same == "一致" else "warn", "公共 DNS %s" % p["server"],
                    "%s（%s ms，与系统解析%s）" % (", ".join(sorted(vals)), p["elapsed_ms"], same))
            elif p["ok"]:
                add("warn", "公共 DNS %s 无 A 记录" % p["server"], "rcode=%s" % p["rcode"])
            else:
                add("warn", "公共 DNS %s 不可达" % p["server"], p["error"] or "")

    # 5. DNS 服务器连通性
    pings = []
    for s in (servers[:3] + ["223.5.5.5"]):
        ok, rtt = ping_ip(s)
        pings.append({"server": s, "ok": ok, "rtt_ms": rtt})
    report["dns_ping"] = pings
    for p in pings:
        if p["ok"] and p["rtt_ms"] is not None and p["rtt_ms"] > 150:
            add("warn", "DNS %s 延迟偏高" % p["server"], "%d ms" % p["rtt_ms"])

    # 6. 结论
    fails = [c for c in checks if c["level"] == "fail"]
    warns = [c for c in checks if c["level"] == "warn"]
    report["summary"] = {"fail": len(fails), "warn": len(warns),
                         "conclusion": "解析正常" if not fails else "解析存在问题"}
    return report


def report_lines(rep):
    """把 diagnose() 的结果转成给终端/文本框看的纯文本"""
    lines = []
    lines.append("域名: %s" % rep.get("domain"))
    lines.append("DNS 服务器: %s" % (", ".join(rep.get("system_dns") or []) or "（未配置）"))
    sr = rep.get("system_resolve") or {}
    if sr.get("ok"):
        lines.append("系统解析: %s  (%s ms)" % (", ".join(sr.get("addresses", [])), sr.get("elapsed_ms")))
    else:
        lines.append("系统解析: 失败 - %s" % sr.get("error"))
    lines.append("")
    lines.append("检查项:")
    for c in rep.get("checks", []):
        mark = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}.get(c["level"], "[?]   ")
        lines.append("  %s %s %s" % (mark, c["title"], ("- " + c["detail"]) if c.get("detail") else ""))
    return "\n".join(lines)


# ---------------------------------------------------------------- DNS 测速排行
BENCH_SERVERS = [
    ("阿里 DNS", "223.5.5.5"), ("阿里 DNS 2", "223.6.6.6"),
    ("腾讯 DNSPod", "119.29.29.29"), ("腾讯 DNS", "182.254.116.116"),
    ("114 DNS", "114.114.114.114"), ("114 DNS 2", "114.114.115.115"),
    ("百度 DNS", "180.76.76.76"), ("字节 DNS", "180.184.1.1"),
    ("Google DNS", "8.8.8.8"), ("Cloudflare", "1.1.1.1"), ("Quad9", "9.9.9.9"),
]


def benchmark_dns(domain="www.baidu.com", timeout=2.0):
    """对所有公共 DNS 并发测速：延迟 / 是否应答 / 解析结果。返回排序后的列表"""
    from concurrent.futures import ThreadPoolExecutor

    def one(item):
        name, server = item
        res = dns_query(domain, "A", server, timeout)
        vals = sorted({a["value"] for a in res.get("answers", []) if a["type"] == "A"})
        return {"name": name, "server": server, "ok": bool(res["ok"] and res.get("rcode") == 0),
                "ms": res.get("elapsed_ms"), "answers": vals,
                "error": res.get("error") or ("" if res.get("rcode") in (0, None) else "rcode=%s" % res.get("rcode"))}

    with ThreadPoolExecutor(max_workers=len(BENCH_SERVERS)) as pool:
        rows = list(pool.map(one, BENCH_SERVERS))
    rows.sort(key=lambda r: (0 if r["ok"] else 1, r["ms"] if r["ms"] is not None else 99999))
    return rows
