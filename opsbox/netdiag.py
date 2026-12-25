# -*- coding: utf-8 -*-
"""opsbox · 网络诊断与修复（思路移植自 GitHub 开源项目 aicbbuu/aicbbuu-network-tools 的 netdiag）

设计照搬它的「证据链」思路：
    物理层 → 网关 ping
    链路层 → TCP 443 到公网裸 IP（不掺 DNS）
    解析层 → DNS 解析域名
    应用层 → HTTPS 请求
每一层都有前置条件，前面不通就不下后面的结论；再给出修复动作（含风险说明、是否断网、是否要重启）。
"""
from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import tempfile
import time
import urllib.request

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

PROBE_IP = "223.6.6.6"          # 国内公共 DNS 节点，作为「能不能出网」的判据
PROBE_DOMAIN = "www.microsoft.com"
PROBE_URL = "https://www.microsoft.com"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# ---------------------------------------------------------------- 修复动作
# readonly: 只查看不改；offline: 执行期间断网；reboot: 需重启；risk: low/mid/high
FIXES = [
    {"key": "flushdns", "title": "清空 DNS 缓存", "cmd": [["ipconfig", "/flushdns"]],
     "summary": "丢弃系统缓存的域名解析结果", "effect": "下次访问会重新解析。不会断网。",
     "offline": False, "reboot": False, "risk": "low", "readonly": False},
    {"key": "ip_show", "title": "查看当前 IP 配置", "cmd": [["ipconfig", "/all"]],
     "summary": "显示完整 IP 配置（含每张网卡）", "effect": "只读，不修改任何东西。",
     "offline": False, "reboot": False, "risk": "low", "readonly": True},
    {"key": "winsock_show", "title": "查看 Winsock 目录", "cmd": [["netsh", "winsock", "show", "catalog"]],
     "summary": "列出当前加载的 Winsock 组件", "effect": "只读，不需要管理员。",
     "offline": False, "reboot": False, "risk": "low", "readonly": True},
    {"key": "renew", "title": "重新获取 IP 地址", "cmd": [["ipconfig", "/release"], ["ipconfig", "/renew"]],
     "summary": "让网卡向 DHCP 重新申请地址", "effect": "执行期间会短暂断网（几秒到一分钟）。",
     "offline": True, "reboot": False, "risk": "mid", "readonly": False,
     "note": "适用于 IP 冲突 / 改了 MAC 后地址没变。远程操作时不要点。"},
    {"key": "reset_proxy", "title": "重置 WinHTTP 代理", "cmd": [["netsh", "winhttp", "reset", "proxy"]],
     "summary": "清除系统级代理设置", "effect": "影响使用 WinHTTP 的程序；手动配的代理会被清掉。",
     "offline": False, "reboot": False, "risk": "mid", "readonly": False},
    {"key": "tcp_reset", "title": "重置 TCP/IP 协议栈", "cmd": [["netsh", "int", "ip", "reset"]],
     "summary": "把 TCP/IP 配置恢复为出厂状态", "effect": "需重启生效；会清掉手动配置的 IP/网关/DNS/静态路由。",
     "offline": True, "reboot": True, "risk": "high", "readonly": False,
     "note": "仅在网络配置被改乱时使用。"},
    {"key": "winsock_reset", "title": "重置 Winsock 目录", "cmd": [["netsh", "winsock", "reset"]],
     "summary": "重建 Winsock 协议目录", "effect": "必须重启才生效；针对装过 VPN/加速器后网络坏了。",
     "offline": True, "reboot": True, "risk": "high", "readonly": False},
    {"key": "dns_ali", "title": "DNS 改为阿里 223.5.5.5 / 223.6.6.6", "cmd": "SET_DNS:223.5.5.5,223.6.6.6",
     "summary": "把当前活动网卡的 DNS 设为阿里公共 DNS", "effect": "立即生效；会覆盖 DHCP 下发的 DNS。",
     "offline": False, "reboot": False, "risk": "mid", "readonly": False},
    {"key": "dns_tencent", "title": "DNS 改为腾讯 119.29.29.29 / 182.254.116.116", "cmd": "SET_DNS:119.29.29.29,182.254.116.116",
     "summary": "把当前活动网卡的 DNS 设为腾讯 DNSPod", "effect": "立即生效；会覆盖 DHCP 下发的 DNS。",
     "offline": False, "reboot": False, "risk": "mid", "readonly": False},
    {"key": "dns_dhcp", "title": "DNS 改回自动获取（DHCP）", "cmd": "SET_DNS:dhcp",
     "summary": "把 DNS 设回「自动获得 DNS 服务器地址」", "effect": "立即生效；恢复路由器下发的 DNS。",
     "offline": False, "reboot": False, "risk": "low", "readonly": False},
]

FIX_BY_KEY = {f["key"]: f for f in FIXES}


def fix_commands(fix, iface=None):
    """把修复动作展开成命令行列表；SET_DNS:* 依赖网卡名"""
    cmd = fix["cmd"]
    if isinstance(cmd, str) and cmd.startswith("SET_DNS:"):
        value = cmd.split(":", 1)[1]
        name = iface or default_iface_name()
        if value == "dhcp":
            return [["netsh", "interface", "ip", "set", "dns", "name=%s" % name, "dhcp"],
                    ["netsh", "interface", "ip", "set", "dns", "name=%s" % name, "dhcp",
                     "validate=no"]]
        servers = value.split(",")
        out = [["netsh", "interface", "ip", "set", "dns", "name=%s" % name, "static", servers[0], "primary"]]
        for i, s in enumerate(servers[1:], 2):
            out.append(["netsh", "interface", "ip", "add", "dns", "name=%s" % name, s, "index=%d" % i])
        return out
    return [list(c) for c in cmd]


def default_iface_name() -> str:
    """当前活动网卡的名字（netsh 用）"""
    try:
        from . import netinfo
        snap = netinfo.snapshot()
        for a in snap.get("adapters", []):
            if a.get("active") and a.get("name"):
                return a["name"]
    except Exception:
        pass
    return "以太网"


# ---------------------------------------------------------------- 执行修复
def _run(cmd, timeout=120):
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=CREATE_NO_WINDOW, timeout=timeout)
        from .util import decode_bytes
        return proc.returncode, decode_bytes(proc.stdout or b"")
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)


def run_fix(key, iface=None):
    """执行修复动作。返回 (ok, 输出文本)。需要管理员的动作会自动走 UAC 提权。"""
    fix = FIX_BY_KEY.get(key)
    if not fix:
        return False, "未知的修复项: %s" % key
    cmds = fix_commands(fix, iface)

    if fix["readonly"] or is_admin():
        out, ok = [], True
        for c in cmds:
            rc, text = _run(c)
            out.append("> %s\n%s" % (" ".join(c), text.strip()))
            if rc != 0:
                ok = False
                break
        return ok, "\n".join(out)

    # 非管理员：写临时 bat，ShellExecuteW runas 提权（会弹 UAC）
    fd, path = tempfile.mkstemp(suffix=".bat", prefix="opsbox_fix_")
    os.close(fd)
    try:
        with open(path, "w", encoding="gbk", errors="replace") as fh:
            fh.write("@echo off\r\nchcp 65001 >nul\r\n")
            for c in cmds:
                fh.write("echo > %s\r\n" % " ".join(c))
                fh.write(" ".join(c) + "\r\n")
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", os.environ.get("COMSPEC", "cmd.exe"),
                                                  '/c "%s"' % path, None, 0)
        if rc <= 32:
            return False, "未获得管理员权限（UAC 被取消），命令没有执行"
        return True, "已通过 UAC 提权执行：\n" + "\n".join(" ".join(c) for c in cmds)
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


# ---------------------------------------------------------------- 分层诊断
def _step(name, status, detail, evidence=None):
    return {"name": name, "status": status, "detail": detail, "evidence": evidence or []}


def chain_diagnose(domain=PROBE_DOMAIN):
    """自底向上四层探测，返回 {steps, conclusion, advice}"""
    steps = []
    gw = ""
    try:
        from . import netinfo
        snap = netinfo.snapshot()
        gw = netinfo.primary_gateway(snap) or ""
    except Exception:
        pass

    # ---- 1. 物理层：网关
    if gw:
        from .scanners import ping_once
        ok = ping_once(gw, 1000)
        steps.append(_step("① 网关连通（物理层）", "ok" if ok else "bad",
                           "网关 %s %s" % (gw, "可达" if ok else "ping 不通"),
                           ["ping %s -> %s" % (gw, "reply" if ok else "timeout")]))
        if not ok:
            return _conclude(steps, "问题在本地链路：网关都不通，后面的 DNS/网站必然也打不开。",
                             ["检查网线/Wi-Fi 是否连接", "重启路由器或网卡", "看 ipconfig 里网关是否正确"])
    else:
        steps.append(_step("① 网关连通（物理层）", "unknown", "没有读到默认网关", []))
        return _conclude(steps, "本机没有默认网关，可能没连上网络或 DHCP 失败。",
                         ["检查网线/Wi-Fi", "ipconfig /renew 重新获取地址"])

    # ---- 2. 链路层：TCP 443 到裸 IP（不掺 DNS）
    t0 = time.time()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(4)
    rc = sock.connect_ex((PROBE_IP, 443))
    sock.close()
    ms = int((time.time() - t0) * 1000)
    layer2_ok = rc == 0
    steps.append(_step("② 公网 TCP 443（链路层）", "ok" if layer2_ok else "bad",
                       "连接 %s:443 %s（%d ms）" % (PROBE_IP, "成功" if layer2_ok else "失败", ms), []))
    if not layer2_ok:
        # 换 80 端口再试一次，区分「443 被拦」和「完全没网」
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(4)
        rc80 = sock.connect_ex((PROBE_IP, 80))
        sock.close()
        if rc80 == 0:
            return _conclude(steps, "能连外网 80 但 443 不通：多半是防火墙/安全软件拦了 HTTPS。",
                             ["检查杀软防火墙规则", "换网段或热点试试"])
        return _conclude(steps, "出不了公网：本地到运营商这一层就断了。",
                         ["重启光猫/路由器", "确认宽带是否欠费", "检查防火墙是否禁用了程序联网"])

    # ---- 3. 解析层：DNS
    t0 = time.time()
    try:
        infos = socket.getaddrinfo(domain, None)
        addrs = sorted({i[4][0] for i in infos if ":" not in i[4][0]})
        dns_ok = bool(addrs)
        dns_ms = int((time.time() - t0) * 1000)
        steps.append(_step("③ DNS 解析（解析层）", "ok" if dns_ok else "bad",
                           "%s -> %s（%d ms）" % (domain, ", ".join(addrs[:4]) or "无 A 记录", dns_ms)))
    except Exception as exc:  # noqa: BLE001
        dns_ok = False
        steps.append(_step("③ DNS 解析（解析层）", "bad", "%s 解析失败：%s" % (domain, exc)))
        return _conclude(steps, "公网能通但域名解析不了：问题在 DNS。",
                         ["点「清空 DNS 缓存」后再试", "把 DNS 改成阿里 223.5.5.5 或腾讯 119.29.29.29",
                          "检查 hosts 是否被改过"])

    # ---- 4. 应用层：HTTPS
    try:
        req = urllib.request.Request(PROBE_URL, headers={"User-Agent": "opsbox/2.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            code = resp.status
        steps.append(_step("④ HTTPS 请求（应用层）", "ok", "%s -> HTTP %s" % (PROBE_URL, code)))
    except Exception as exc:  # noqa: BLE001
        steps.append(_step("④ HTTPS 请求（应用层）", "bad", "%s 请求失败：%s" % (PROBE_URL, exc)))
        return _conclude(steps, "DNS 能解析但 HTTPS 打不开：多半是代理、TLS 或安全软件拦截。",
                         ["检查系统代理（Internet 选项 → 连接 → 局域网设置）", "点「重置 WinHTTP 代理」",
                          "临时关掉杀软的 HTTPS 扫描"])

    return _conclude(steps, "网络各层都正常，未发现故障。", [])


def _conclude(steps, conclusion, advice):
    bad = [s for s in steps if s["status"] == "bad"]
    return {"steps": steps, "conclusion": conclusion, "advice": advice,
            "broken": bad[0]["name"] if bad else None,
            "ok": not bad}


# ---------------------------------------------------------------- 其它只读检查
def local_facts():
    """不联网就能拿到的排障信息：代理、hosts 条数、MTU、DNS"""
    facts = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
            try:
                facts["proxy_enable"] = bool(winreg.QueryValueEx(k, "ProxyEnable")[0])
            except OSError:
                facts["proxy_enable"] = False
            try:
                facts["proxy_server"] = winreg.QueryValueEx(k, "ProxyServer")[0]
            except OSError:
                facts["proxy_server"] = ""
    except Exception:
        facts["proxy_enable"] = None
    try:
        from . import dnscheck
        facts["dns_servers"] = dnscheck.get_dns_servers()
        facts["hosts"] = len(dnscheck.read_hosts())
    except Exception:
        facts["dns_servers"] = []
        facts["hosts"] = 0
    try:
        from . import netinfo
        snap = netinfo.snapshot()
        facts["gateway"] = netinfo.primary_gateway(snap)
        facts["adapters"] = [a["name"] for a in snap.get("adapters", []) if a.get("active")]
    except Exception:
        facts["gateway"] = ""
    return facts
