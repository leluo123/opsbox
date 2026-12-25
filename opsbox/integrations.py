# -*- coding: utf-8 -*-
"""opsbox · 外部开源运维工具集成层（GitHub 高星项目，有就用、没有可一键装）

集成清单（star 数为 2026-12 查询，说明见 README「参考 / 借鉴的开源项目」）：

  ripgrep   BurntSushi/ripgrep        71.2k★  文本搜索加速（fileops.grep 自动优先走它）
  fd        sharkdp/fd                45.6k★  文件查找加速（fileops.find 自动优先走它）
  glances   nicolargo/glances         34.1k★  实时监控看板（glances -w 起 web 看板）
  winget    microsoft/winget-cli      26.8k★  软件包管理（列表 / 升级 / 安装）
  fastfetch fastfetch-cli/fastfetch   25.7k★  一屏系统信息
  osquery   osquery/osquery           23.9k★  SQL 查主机（进程/端口/启动项/软件包）
  RustScan  bee-san/RustScan          21.0k★  超快端口扫描
  duf       muesli/duf                15.4k★  磁盘占用总览
  nmap      nmap/nmap                 14.4k★  服务/版本识别（端口扫描增强）
  dust      bootandy/dust             12.9k★  目录占用排行
  iperf3    esnet/iperf                8.9k★  吞吐测速

所有调用都走 shellrun.run_process（CREATE_NO_WINDOW 静默），不弹黑框。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from .shellrun import CREATE_NO_WINDOW, run_process

# ================================================================ 工具清单
TOOLS = [
    {"key": "rg", "name": "ripgrep", "repo": "BurntSushi/ripgrep", "stars": "71.2k",
     "exe": "rg", "winget": "BurntSushi.ripgrep.MSVC", "ver_args": ["--version"],
     "desc": "超快文本搜索（fileops.grep 自动加速）"},
    {"key": "fd", "name": "fd", "repo": "sharkdp/fd", "stars": "45.6k",
     "exe": "fd", "winget": "sharkdp.fd", "ver_args": ["--version"],
     "desc": "超快文件查找（fileops.find 自动加速）"},
    {"key": "glances", "name": "Glances", "repo": "nicolargo/glances", "stars": "34.1k",
     "exe": "glances", "winget": "Nicolargo.Glances", "ver_args": ["--version"],
     "desc": "实时监控看板（glances -w → 浏览器打开 61208）"},
    {"key": "winget", "name": "WinGet", "repo": "microsoft/winget-cli", "stars": "26.8k",
     "exe": "winget", "winget": "Microsoft.AppInstaller", "ver_args": ["--version"],
     "desc": "Windows 包管理器（软件升级 / 安装）"},
    {"key": "fastfetch", "name": "fastfetch", "repo": "fastfetch-cli/fastfetch", "stars": "25.7k",
     "exe": "fastfetch", "winget": "Fastfetch-cli.Fastfetch", "ver_args": ["--version"],
     "desc": "一屏系统信息（neofetch 升级版）"},
    {"key": "osquery", "name": "osquery", "repo": "osquery/osquery", "stars": "23.9k",
     "exe": "osqueryi", "winget": "osquery.osquery", "ver_args": ["--version"],
     "desc": "SQL 查主机：进程 / 端口 / 启动项 / 软件包"},
    {"key": "rustscan", "name": "RustScan", "repo": "bee-san/RustScan", "stars": "21.0k",
     "exe": "rustscan", "winget": "RustScan.RustScan", "ver_args": ["--version"],
     "desc": "超快端口扫描（几秒扫完 65535 端口）"},
    {"key": "duf", "name": "duf", "repo": "muesli/duf", "stars": "15.4k",
     "exe": "duf", "winget": "muesli.duf", "ver_args": ["--version"],
     "desc": "磁盘占用 / 剩余总览"},
    {"key": "nmap", "name": "nmap", "repo": "nmap/nmap", "stars": "14.4k",
     "exe": "nmap", "winget": "Insecure.Nmap", "ver_args": ["--version"],
     "desc": "服务 / 版本识别（端口扫描增强）"},
    {"key": "dust", "name": "dust", "repo": "bootandy/dust", "stars": "12.9k",
     "exe": "dust", "winget": "bootandy.dust", "ver_args": ["--version"],
     "desc": "目录占用排行（du 的可视化替代）"},
    {"key": "iperf3", "name": "iperf3", "repo": "esnet/iperf", "stars": "8.9k",
     "exe": "iperf3", "winget": "ar51an.iperf3", "ver_args": ["--version"],
     "desc": "网络吞吐测速（-c host -p 5201）"},
]


def _first_line(text, n=120):
    for ln in (text or "").splitlines():
        if ln.strip():
            return ln.strip()[:n]
    return ""


def detect():
    """返回 {key: {found, path, version}}"""
    out = {}
    for t in TOOLS:
        path = shutil.which(t["exe"])
        rec = {"found": bool(path), "path": path or "", "version": ""}
        if path:
            try:
                rc, txt, _ = run_process([path] + t["ver_args"], timeout=8)
                rec["version"] = _first_line(txt)
            except Exception:
                pass
        out[t["key"]] = rec
    return out


def detect_summary():
    d = detect()
    got = [t["name"] for t in TOOLS if d[t["key"]]["found"]]
    miss = [t["name"] for t in TOOLS if not d[t["key"]]["found"]]
    return {"found": got, "missing": miss, "raw": d}


# ================================================================ winget
def winget_run(args, timeout=180):
    exe = shutil.which("winget") or "winget.exe"
    rc, out, el = run_process([exe] + list(args) + ["--disable-interactivity"], timeout=timeout)
    return rc, out


def winget_upgradable(timeout=120):
    """解析 `winget upgrade` 表格 → [{name, id, ver, avail, source}]"""
    rc, out = winget_run(["upgrade", "--include-unknown"], timeout=timeout)
    rows = []
    started = False
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("---"):
            started = True
            continue
        if not started:
            continue
        parts = re.split(r"\s{2,}", s)
        if len(parts) >= 4 and not s.startswith(("升级", "Upgrade", "已找到", "Found")):
            rows.append({"name": parts[0], "id": parts[1], "ver": parts[2],
                         "avail": parts[3], "source": parts[4] if len(parts) > 4 else ""})
    return rows, rc, out


def winget_upgrade(package_id, timeout=600):
    return winget_run(["upgrade", "--id", package_id, "--silent", "--accept-source-agreements",
                       "--accept-package-agreements"], timeout=timeout)


def winget_install(package_id, timeout=900):
    return winget_run(["install", "--id", package_id, "--silent",
                       "--accept-source-agreements", "--accept-package-agreements"], timeout=timeout)


def winget_search(keyword, timeout=60):
    rc, out = winget_run(["search", keyword], timeout=timeout)
    rows = []
    started = False
    for line in out.splitlines():
        if line.strip().startswith("---"):
            started = True
            continue
        if started and line.strip():
            parts = re.split(r"\s{2,}", line.strip())
            if len(parts) >= 2:
                rows.append({"name": parts[0], "id": parts[1],
                             "ver": parts[2] if len(parts) > 2 else "",
                             "source": parts[3] if len(parts) > 3 else ""})
    return rows, rc, out


def install_tool(key):
    """按 TOOLS 里登记的 winget id 安装某个集成工具"""
    for t in TOOLS:
        if t["key"] == key:
            return winget_install(t["winget"])
    return 1, "未知工具: %s" % key


# ================================================================ osquery
OSQ_PRESETS = [
    ("监听中的端口", "SELECT pid, name, local_address, local_port, protocol, state FROM listening_ports ORDER BY local_port"),
    ("运行中的进程 TOP", "SELECT pid, name, path, resident_size FROM processes ORDER BY resident_size DESC LIMIT 40"),
    ("开机启动项（注册表 Run）", "SELECT key, name, path, type FROM startup_items LIMIT 80"),
    ("已安装软件", "SELECT name, version, install_source FROM programs ORDER BY name LIMIT 100"),
    ("本地用户", "SELECT uid, gid, username, description, directory FROM users"),
    ("网络接口", "SELECT interface, address, mask, broadcast FROM interface_addresses"),
    ("已建立连接", "SELECT pid, local_address, local_port, remote_address, remote_port, state FROM process_open_sockets WHERE state = 'ESTABLISHED' LIMIT 50"),
    ("USB 设备（注册表）", "SELECT * FROM registry WHERE path LIKE 'HKEY_LOCAL_MACHINE\\\\SYSTEM\\\\CurrentControlSet\\\\Enum\\\\USB\\\\%%' LIMIT 30"),
    ("服务", "SELECT name, display_name, start_type, status FROM services LIMIT 120"),
    ("计划任务", "SELECT name, path, state, action FROM scheduled_tasks LIMIT 80"),
]


def osquery(sql, timeout=60):
    """osqueryi --json → (rows, 错误文本)"""
    exe = shutil.which("osqueryi")
    if not exe:
        return None, "没装 osquery（winget install osquery.osquery，或到 github.com/osquery/osquery/releases 下载）"
    rc, out, _ = run_process([exe, "--json", sql], timeout=timeout)
    txt = (out or "").strip()
    if not txt:
        return None, "osquery 无输出（rc=%s）" % rc
    # osqueryi 可能先打印一段日志，取第一段合法 JSON 数组
    i = txt.find("[")
    if i < 0:
        return None, txt[:300]
    try:
        data = json.loads(txt[i:])
    except ValueError:
        return None, txt[:300]
    return data, None


# ================================================================ nmap
def nmap_scan(target, ports="1-1024", timeout=300, extra=None):
    """nmap -Pn -sV -oX - → [{host, port, state, service, version}]"""
    exe = shutil.which("nmap")
    if not exe:
        return None, "没装 nmap（winget install Insecure.Nmap）"
    args = [exe, "-Pn", "-sV", "--version-light", "-p", str(ports), "-oX", "-", str(target)]
    if extra:
        args += list(extra)
    rc, out, _ = run_process(args, timeout=timeout)
    try:
        root = ET.fromstring(out[out.index("<"):])
    except Exception:
        return None, "nmap 输出解析失败: %s" % (out or "")[:200]
    rows = []
    for host in root.findall("host"):
        addr = ""
        for a in host.findall("address"):
            if a.get("addrtype") == "ipv4":
                addr = a.get("addr")
        for port in host.findall("ports/port"):
            st = port.find("state").get("state") if port.find("state") is not None else ""
            svc = port.find("service")
            rows.append({"host": addr or target, "port": port.get("portid"), "state": st,
                         "service": (svc.get("name") if svc is not None else ""),
                         "version": " ".join(x for x in [
                             svc.get("product") if svc is not None else "",
                             svc.get("version") if svc is not None else ""] if x)})
    return rows, None


# ================================================================ iperf3
IPERF_SERVERS = [
    "speedtest.wtnet.de", "iperf.he.net", "iperf3.moji.fr",
    "speedtest4.tele2.net", "echo.nfoservers.com",
]


def iperf3_test(host, port=5201, seconds=5, reverse=False, timeout=90):
    """iperf3 -c host -J → {ok, mbps, direction, raw}"""
    exe = shutil.which("iperf3")
    if not exe:
        return {"ok": False, "err": "没装 iperf3（winget install ar51an.iperf3）"}
    args = [exe, "-c", str(host), "-p", str(port), "-t", str(int(seconds)), "-J"]
    if reverse:
        args.append("-R")
    rc, out, el = run_process(args, timeout=timeout)
    try:
        j = json.loads(out[out.index("{"):])
    except Exception:
        return {"ok": False, "err": "iperf3 输出解析失败 rc=%s: %s" % (rc, (out or "")[:200])}
    if "error" in j:
        return {"ok": False, "err": str(j["error"])[:200]}
    end = j.get("end") or {}
    bps = (end.get("sum_received") or end.get("sum") or {}).get("bits_per_second")
    if not bps:
        return {"ok": False, "err": "没拿到速率"}
    return {"ok": True, "mbps": bps / 1e6, "direction": "上行(电脑→服务器)" if reverse else "下行(服务器→电脑)",
            "host": host, "port": port}


# ================================================================ glances
def glances_available():
    return shutil.which("glances") is not None


def glances_start(port=61208):
    """后台起 `glances -w`（web 看板），返回 (url, proc|None, 说明)"""
    if not glances_available():
        return None, None, "没装 glances（winget install Nicolargo.Glances 或 pip install glances[web]）"
    try:
        s = socket.socket()
        s.settimeout(0.4)
        if s.connect_ex(("127.0.0.1", int(port))) == 0:
            s.close()
            return "http://127.0.0.1:%d" % port, None, "已经在跑了"
        s.close()
    except Exception:
        pass
    exe = shutil.which("glances")
    proc = subprocess.Popen([exe, "-w", "--port", str(port), "--disable-check-update"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=CREATE_NO_WINDOW)
    for _ in range(30):
        time.sleep(0.5)
        s = socket.socket()
        s.settimeout(0.4)
        ok = s.connect_ex(("127.0.0.1", int(port))) == 0
        s.close()
        if ok:
            return "http://127.0.0.1:%d" % port, proc, "已启动"
    return None, proc, "glances 起了但端口没开"


# ================================================================ 其它：用外部工具加速
def rg_search(pattern, path=".", timeout=60):
    """用 ripgrep 搜（有就返回 rows，没有返回 None）"""
    exe = shutil.which("rg")
    if not exe:
        return None
    rc, out, _ = run_process([exe, "--line-number", "--no-heading", "--color", "never", pattern, path],
                             timeout=timeout)
    rows = []
    for ln in (out or "").splitlines()[:500]:
        m = re.match(r"^(.*?):(\d+):(.*)$", ln)
        if m:
            rows.append({"file": m.group(1), "line": m.group(2), "text": m.group(3)[:300]})
    return rows


def fd_find(pattern, path=".", timeout=60):
    exe = shutil.which("fd")
    if not exe:
        return None
    rc, out, _ = run_process([exe, "--glob", "--color", "never", pattern, path], timeout=timeout)
    return [ln for ln in (out or "").splitlines()[:1000]]
