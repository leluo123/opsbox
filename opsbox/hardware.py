# -*- coding: utf-8 -*-
"""opsbox · 设备信息采集：型号 / 系统版本 / 硬件配置 / 硬盘健康（寿命）/ 存储剩余"""
from __future__ import annotations

import json
import os
import platform
import shutil
import string
import time

from .shellrun import run_ps

_PS_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$out = @{}
$out.cs  = Get-CimInstance Win32_ComputerSystem | Select-Object -First 1 Name,Manufacturer,Model,TotalPhysicalMemory
$out.os  = Get-CimInstance Win32_OperatingSystem | Select-Object -First 1 Caption,Version,BuildNumber,OSArchitecture,InstallDate,LastBootUpTime
$out.cpu = @(Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed)
$out.mem = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,Manufacturer,PartNumber)
$out.gpu = @(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM)
$out.pd  = @(Get-PhysicalDisk | Select-Object FriendlyName,MediaType,Size,HealthStatus,OperationalStatus,BusType)
$rel = @()
foreach ($d in (Get-PhysicalDisk)) {
  $rc = $null
  try { $rc = $d | Get-StorageReliabilityCounter -ErrorAction Stop } catch { }
  if ($rc) {
    $rel += [pscustomobject]@{ FriendlyName = $d.FriendlyName; Wear = $rc.Wear; Temperature = $rc.Temperature; PowerOnHours = $rc.PowerOnHours; ReadErrors = $rc.ReadErrorsTotal; WriteErrors = $rc.WriteErrorsTotal }
  }
}
$out.rel = $rel
$out | ConvertTo-Json -Depth 5 -Compress
"""


# ---------------------------------------------------------------- 小工具
def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _parse_json(text):
    if not text:
        return None
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        return None
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        return None


def _from_dotnet_date(value):
    """"/Date(1777618466000)/" -> '2026-05-01 17:34'"""
    try:
        if isinstance(value, str) and value.startswith("/Date("):
            ms = int(value[6:value.index(")")])
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(ms / 1000.0))
        if isinstance(value, (int, float)):
            return time.strftime("%Y-%m-%d %H:%M", time.localtime(value))
    except Exception:
        pass
    return ""


def win_version():
    """注册表里的 Windows 版本信息（DisplayVersion / Build / UBR）"""
    info = {}
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
            def query(name):
                try:
                    return winreg.QueryValueEx(key, name)[0]
                except OSError:
                    return None
            info = {
                "product": query("ProductName"),
                "display": query("DisplayVersion") or query("ReleaseId") or "",
                "build": query("CurrentBuildNumber") or "",
                "ubr": query("UBR"),
            }
    except Exception:
        pass
    return info


def volumes():
    """所有可用盘符的容量信息"""
    out = []
    for letter in string.ascii_uppercase:
        root = "%s:\\" % letter
        if not os.path.exists(root):
            continue
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        if usage.total <= 0:
            continue
        out.append({"mount": root, "total": usage.total, "used": usage.used, "free": usage.free,
                    "percent": round(usage.used * 100.0 / usage.total, 1)})
    return out


# ---------------------------------------------------------------- 汇总
def collect():
    info = {"collected_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    hw = {}
    try:
        rc, out, _elapsed = run_ps(_PS_SCRIPT, timeout=90)
        hw = _parse_json(out) or {}
    except Exception:
        hw = {}

    cs = hw.get("cs") or {}
    os_info = hw.get("os") or {}
    cpus = _as_list(hw.get("cpu"))
    mems = _as_list(hw.get("mem"))
    gpus = _as_list(hw.get("gpu"))
    pds = _as_list(hw.get("pd"))
    rels = _as_list(hw.get("rel"))

    info["hostname"] = cs.get("Name") or platform.node()
    info["manufacturer"] = cs.get("Manufacturer") or ""
    info["model"] = (cs.get("Model") or "").strip()
    info["os_caption"] = os_info.get("Caption") or platform.system()
    info["os_version"] = os_info.get("Version") or platform.version()
    info["os_build"] = os_info.get("BuildNumber") or ""
    info["os_arch"] = os_info.get("OSArchitecture") or platform.machine()
    info["install_date"] = _from_dotnet_date(os_info.get("InstallDate"))
    info["boot_time"] = _from_dotnet_date(os_info.get("LastBootUpTime"))

    version = win_version()
    info["os_display"] = version.get("display") or ""
    if version.get("ubr") is not None and info["os_build"]:
        info["os_build_full"] = "%s.%s" % (info["os_build"], version["ubr"])
    else:
        info["os_build_full"] = info["os_build"]
    info["os_version_text"] = ("%s %s (Build %s)" % (
        info["os_caption"], info["os_display"], info["os_build_full"])).replace("  ", " ")

    if cpus:
        cpu = cpus[0] or {}
        info["cpu_name"] = (cpu.get("Name") or "").strip()
        info["cpu_cores"] = cpu.get("NumberOfCores")
        info["cpu_threads"] = cpu.get("NumberOfLogicalProcessors")
        info["cpu_mhz"] = cpu.get("MaxClockSpeed")
    else:
        info["cpu_name"] = platform.processor() or "未知"
        info["cpu_cores"] = info["cpu_threads"] = os.cpu_count()
        info["cpu_mhz"] = None

    modules = []
    for m in mems:
        if not isinstance(m, dict):
            continue
        modules.append({
            "capacity_gb": round((m.get("Capacity") or 0) / 1024 ** 3, 1),
            "speed": m.get("Speed"),
            "manufacturer": (m.get("Manufacturer") or "").strip(),
            "part": (m.get("PartNumber") or "").strip(),
        })
    info["mem_modules"] = modules
    info["mem_total"] = cs.get("TotalPhysicalMemory") or sum(
        int(m["capacity_gb"] * 1024 ** 3) for m in modules)

    info["gpus"] = []
    for g in gpus:
        if not isinstance(g, dict) or not g.get("Name"):
            continue
        if "Virtual" in g["Name"] or "Basic Display" in g["Name"] or "IddDriver" in g["Name"]:
            continue  # 跳过虚拟显示适配器
        vram = g.get("AdapterRAM") or 0
        label = g["Name"] + ("（%.0f GB 显存）" % (vram / 1024 ** 3) if vram else "")
        info["gpus"].append(label)

    rel_map = {}
    for r in rels:
        if isinstance(r, dict) and r.get("FriendlyName"):
            rel_map[r["FriendlyName"]] = r

    disks = []
    for d in pds:
        if not isinstance(d, dict) or not d.get("FriendlyName"):
            continue
        r = rel_map.get(d["FriendlyName"], {})
        wear = r.get("Wear")
        disks.append({
            "name": d["FriendlyName"],
            "media": d.get("MediaType") or "",
            "bus": d.get("BusType") or "",
            "size": d.get("Size") or 0,
            "health": d.get("HealthStatus") or "",
            "status": d.get("OperationalStatus") or "",
            "wear": wear,
            "life": (100 - wear) if isinstance(wear, (int, float)) else None,
            "temp": r.get("Temperature"),
            "power_on_hours": r.get("PowerOnHours"),
        })
    info["disks"] = disks
    info["volumes"] = volumes()
    return info


def summary_text(info=None):
    """给 AI / 命令行看的一小段文本"""
    info = info or collect()
    lines = ["设备: %s %s (%s)" % (info.get("manufacturer", ""), info.get("model", ""), info.get("hostname", ""))]
    lines.append("系统: %s" % info.get("os_version_text"))
    lines.append("CPU: %s  (%s 核 / %s 线程 @ %s MHz)" % (
        info.get("cpu_name"), info.get("cpu_cores"), info.get("cpu_threads"), info.get("cpu_mhz")))
    lines.append("内存: %.1f GB (%d 条)" % (info.get("mem_total", 0) / 1024 ** 3, len(info.get("mem_modules", []))))
    if info.get("gpus"):
        lines.append("显卡: %s" % "; ".join(info["gpus"]))
    for d in info.get("disks", []):
        life = ("寿命 %s%%" % d["life"]) if d.get("life") is not None else "寿命数据不可用(需管理员)"
        lines.append("硬盘: %s %s %s 健康=%s %s" % (
            d["name"], human(d["size"]), d.get("media", ""), d.get("health", "?"), life))
    for v in info.get("volumes", []):
        lines.append("存储 %s: 已用 %.1f%% 剩余 %s" % (v["mount"], v["percent"], human(v["free"])))
    return "\n".join(lines)


def human(num):
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return "%.1f %s" % (num, unit) if unit != "B" else "%d B" % num
        num /= 1024.0
    return str(num)
